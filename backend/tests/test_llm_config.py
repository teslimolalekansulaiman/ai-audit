"""Configuration drives model selection - nothing else does."""

import pytest

from app.llm import LLMConfigurationError, LLMSettings, LLMTarget, ModelRole
from app.llm.adapters import build_adapter
from app.llm.config import HumainProtocol


def humain(**overrides) -> LLMSettings:
    base = {
        "llm_target": "humain",
        "humain_base_url": "https://humain.example/v1",
        "humain_api_key": "secret-value",
        "humain_model": "humain-default",
    }
    return LLMSettings(**{**base, **overrides})


class TestRoleResolution:
    def test_all_roles_can_share_one_model(self):
        """The starting configuration: one HUMAIN model behind every role."""
        settings = humain()
        assert {settings.resolve_model(role).model for role in ModelRole} == {"humain-default"}

    def test_each_role_can_target_a_different_model(self):
        """The later configuration, reached without touching application code."""
        settings = humain(
            llm_role_audit_reasoning_model="humain-reasoning",
            llm_role_document_analysis_model="humain-vision",
            llm_role_rag_generation_model="humain-rag",
            llm_role_report_generation_model="humain-writer",
            llm_embedding_model="humain-embed",
        )
        assert {role: settings.resolve_model(role).model for role in ModelRole} == {
            ModelRole.AUDIT_REASONING: "humain-reasoning",
            ModelRole.DOCUMENT_ANALYSIS: "humain-vision",
            ModelRole.RAG_GENERATION: "humain-rag",
            ModelRole.REPORT_GENERATION: "humain-writer",
            ModelRole.EMBEDDING: "humain-embed",
        }

    def test_role_override_json_sets_more_than_the_model(self):
        settings = humain(
            llm_role_overrides='{"AUDIT_REASONING_MODEL": {"model": "m2", "temperature": 0.1,'
            ' "max_output_tokens": 4096, "context_window": 200000, "capabilities": "json_output"}}'
        )
        spec = settings.resolve_model(ModelRole.AUDIT_REASONING)
        assert (spec.model, spec.temperature, spec.max_output_tokens, spec.context_window) == (
            "m2",
            0.1,
            4096,
            200000,
        )
        # Untouched roles keep the platform default.
        assert settings.resolve_model(ModelRole.RAG_GENERATION).model == "humain-default"

    def test_fallback_identical_to_primary_is_dropped(self):
        settings = humain(llm_fallback_model="humain-default")
        assert settings.resolve_model(ModelRole.AUDIT_REASONING).fallback_model is None


class TestMissingConfiguration:
    def test_missing_base_url_names_the_variable(self):
        with pytest.raises(LLMConfigurationError, match="HUMAIN_BASE_URL"):
            LLMSettings(llm_target="humain").endpoint()

    def test_missing_model_lists_every_way_to_set_it(self):
        # Explicitly blank, so an ambient LLM_DEFAULT_MODEL cannot satisfy it.
        settings = LLMSettings(
            llm_target="openai_compatible", openai_compatible_base_url="https://x/v1", llm_default_model=""
        )
        with pytest.raises(LLMConfigurationError) as error:
            settings.resolve_model(ModelRole.AUDIT_REASONING)
        message = str(error.value)
        assert "AUDIT_REASONING_MODEL" in message and "LLM_DEFAULT_MODEL" in message

    def test_missing_openai_compatible_base_url(self):
        with pytest.raises(LLMConfigurationError, match="OPENAI_COMPATIBLE_BASE_URL"):
            LLMSettings(llm_target="openai_compatible").endpoint()

    def test_unknown_capability_is_rejected_with_the_supported_list(self):
        with pytest.raises(LLMConfigurationError) as error:
            humain(llm_capabilities="json_output,telepathy").resolve_model(ModelRole.AUDIT_REASONING)
        assert "telepathy" in str(error.value) and "json_output" in str(error.value)

    def test_malformed_role_override_json(self):
        with pytest.raises(LLMConfigurationError, match="valid JSON"):
            humain(llm_role_overrides="{not json").resolve_model(ModelRole.AUDIT_REASONING)


class TestSecrets:
    def test_api_key_can_come_from_a_named_environment_variable(self, monkeypatch):
        monkeypatch.setenv("SOME_VAULT_INJECTED_NAME", "injected-secret")
        settings = humain(humain_api_key="", humain_api_key_env="SOME_VAULT_INJECTED_NAME")
        assert settings.endpoint().api_key == "injected-secret"

    def test_describe_never_exposes_the_key(self):
        described = humain().describe()
        assert described["endpoint"]["api_key"] == "set"
        assert "secret-value" not in str(described)

    def test_describe_reports_missing_key(self):
        assert humain(humain_api_key="").describe()["endpoint"]["api_key"] == "not set"


class TestAdapterSelection:
    def test_humain_openai_protocol_uses_the_litellm_adapter(self):
        adapter = build_adapter(humain(humain_protocol="openai"))
        assert adapter.name == "humain-openai"

    def test_humain_native_protocol_uses_the_humain_adapter(self):
        adapter = build_adapter(humain(humain_protocol="native"))
        assert adapter.name == "humain-native"

    def test_development_target_is_separate_from_humain(self):
        adapter = build_adapter(
            LLMSettings(
                llm_target="openai_compatible",
                openai_compatible_base_url="https://dev.example/v1",
                llm_default_model="dev-model",
            )
        )
        assert adapter.name == "openai-compatible"

    def test_default_target_needs_no_credentials(self):
        """So tests and CI run without a model behind them."""
        settings = LLMSettings()
        assert settings.llm_target is LLMTarget.ECHO
        assert build_adapter(settings).name == "echo"

    def test_humain_protocol_defaults_to_openai_compatible(self):
        assert LLMSettings().humain_protocol is HumainProtocol.OPENAI
