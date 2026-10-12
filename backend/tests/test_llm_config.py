"""Configuration drives model selection - nothing else does."""

import pytest
from pydantic import ValidationError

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
            llm_role_sample_drafting_model="humain-small",
            llm_role_classification_model="humain-fast",
            llm_role_case_chat_model="humain-chat",
            llm_role_hypothesis_model="humain-proposer",
            llm_role_challenge_model="humain-sceptic",
            llm_role_translation_model="humain-translator",
            llm_embedding_model="humain-embed",
        )
        assert {role: settings.resolve_model(role).model for role in ModelRole} == {
            ModelRole.AUDIT_REASONING: "humain-reasoning",
            ModelRole.DOCUMENT_ANALYSIS: "humain-vision",
            ModelRole.RAG_GENERATION: "humain-rag",
            ModelRole.REPORT_GENERATION: "humain-writer",
            ModelRole.SAMPLE_DRAFTING: "humain-small",
            ModelRole.CLASSIFICATION: "humain-fast",
            ModelRole.CASE_CHAT: "humain-chat",
            ModelRole.HYPOTHESIS: "humain-proposer",
            ModelRole.CHALLENGE: "humain-sceptic",
            ModelRole.TRANSLATION: "humain-translator",
            ModelRole.EMBEDDING: "humain-embed",
        }

    def test_every_role_is_covered_by_that(self):
        """The test above names each role, so it fails when one is added - which
        is what caught SAMPLE_DRAFTING. This says so out loud, because the
        failure it produces reads as a broken assertion rather than as a
        reminder that a new role needs a variable to reach it."""
        named = {
            ModelRole.AUDIT_REASONING,
            ModelRole.DOCUMENT_ANALYSIS,
            ModelRole.RAG_GENERATION,
            ModelRole.REPORT_GENERATION,
            ModelRole.SAMPLE_DRAFTING,
            ModelRole.CLASSIFICATION,
            ModelRole.CASE_CHAT,
            ModelRole.HYPOTHESIS,
            ModelRole.CHALLENGE,
            ModelRole.TRANSLATION,
            ModelRole.EMBEDDING,
        }
        assert named == set(ModelRole), "a role was added; give it a variable above"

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


class TestReadiness:
    """What an operator is told about whether the AI actually works.

    Every AI capability here degrades to something honest with no model
    configured - the investigation refuses and says why, chat points at the tabs
    holding the data, a letter falls back to its standard wording. That is the
    right behaviour and it is also, at a glance, indistinguishable from a
    platform whose AI does nothing at all. The distinction has to be stated
    somewhere, because nobody will infer it from a working screen.
    """

    async def test_it_reports_the_stand_in_rather_than_appearing_ready(self, client):
        response = await client.get("/api/llm/readiness")
        assert response.status_code == 200
        body = response.json()
        assert body["model_configured"] is False
        assert body["target"] == "echo"
        for name, capability in body["capabilities"].items():
            assert capability["available"] is False, name
            assert capability["blocked_by"], f"{name} must say what is missing"
            assert capability["degrades_to"], f"{name} must say what happens instead"

    async def test_it_says_whether_the_chat_can_look_things_up(self, client):
        """The chat is two products depending on one declaration.

        With tool calling it measures a population and reads a provision before
        answering; without it, it answers from a snapshot written before the
        question was read. Both report as "available", and for months nothing
        said which one was deployed - so an agent that had been switched off by
        a missing word in LLM_CAPABILITIES read, from the screen, as a defect in
        the panel.
        """
        body = (await client.get("/api/llm/readiness")).json()
        conversation = body["capabilities"]["conversation"]

        assert conversation["looks_things_up"] is False
        assert "tool_calling" in conversation["limited_by"]
        assert "LLM_CAPABILITIES" in conversation["limited_by"]

    async def test_a_declared_capability_is_reported_without_a_limitation(self, monkeypatch, client):
        """And the limitation goes away rather than being reworded, so the field
        is a fact about the deployment and not a permanent caveat."""
        from app.llm import config as llm_config

        monkeypatch.setenv("LLM_CAPABILITIES", "json_output,tool_calling")
        llm_config.get_llm_settings.cache_clear()
        try:
            conversation = (await client.get("/api/llm/readiness")).json()["capabilities"]["conversation"]
        finally:
            llm_config.get_llm_settings.cache_clear()

        assert conversation["looks_things_up"] is True
        assert conversation["limited_by"] is None

    async def test_regulatory_citation_is_reported_separately(self, client):
        """A missing corpus is not the same problem as a missing model.

        Connecting one does not fix the other, and reporting them together
        would leave an operator who has configured a model wondering why
        citations still do not appear. The blocker names the corpus, because
        that is the thing they would have to go and fix.
        """
        capability = (await client.get("/api/llm/readiness")).json()["capabilities"]["regulatory_citation"]
        assert "corpus" in capability["blocked_by"]
        assert "invented" in capability["degrades_to"]
        # And it carries what is loaded, so "no citations" and "no corpus" are
        # distinguishable without a second request.
        assert capability["corpus"]["documents"] == 0
        assert capability["corpus"]["retrievable_chunks"] == 0

    async def test_it_states_that_conversation_cannot_change_the_case(self, client):
        body = (await client.get("/api/llm/readiness")).json()
        assert body["read_only_in_conversation"] is True
        assert [t["name"] for t in body["tools"] if t["mutates"]] == ["run_probe"]


class TestABlankSettingIsAnUnsetOne:
    """`.env.example` is copied to `.env` verbatim, and says so on line 1.

    Its prose treats a blank as the way to leave a setting alone - "leave blank
    for LLM_TARGET=echo", "blank means follow LLM_TARGET" - so a blank has to
    mean what the file says it means. The string settings always read one as
    their own empty default; the optional typed ones could not, and the file
    ships five of them blank, so the documented setup path raised five
    validation errors at once before any application code ran.
    """

    BLANK_IN_THE_FILE = {
        "llm_context_window": "LLM_CONTEXT_WINDOW",
        "llm_temperature": "LLM_TEMPERATURE",
        "llm_max_output_tokens": "LLM_MAX_OUTPUT_TOKENS",
        "llm_embedding_dimensions": "LLM_EMBEDDING_DIMENSIONS",
        "embedding_target": "EMBEDDING_TARGET",
    }

    def test_every_blank_typed_setting_reads_as_unset(self):
        settings = LLMSettings(**dict.fromkeys(self.BLANK_IN_THE_FILE, ""))
        for field in self.BLANK_IN_THE_FILE:
            assert getattr(settings, field) is None, f"{field} must read a blank as unset"

    def test_whitespace_is_blank_too(self):
        """An operator who cleared a value may well have left the space behind."""
        assert LLMSettings(llm_temperature="  ").llm_temperature is None

    def test_a_blank_embedding_target_still_follows_the_platform(self):
        """The behaviour the comment in .env.example promises for a blank."""
        settings = LLMSettings(llm_target="anthropic", embedding_target="")
        assert settings.resolved_embedding_target is LLMTarget.ANTHROPIC

    def test_a_real_value_is_still_read(self):
        """The blank is special; a configured value is untouched."""
        settings = LLMSettings(
            llm_temperature="0.2",
            llm_max_output_tokens="4096",
            llm_context_window="200000",
            llm_embedding_dimensions="1024",
            embedding_target="humain",
        )
        assert (settings.llm_temperature, settings.llm_max_output_tokens) == (0.2, 4096)
        assert (settings.llm_context_window, settings.llm_embedding_dimensions) == (200000, 1024)
        assert settings.embedding_target is LLMTarget.HUMAIN

    def test_a_value_that_is_not_a_number_is_still_rejected(self):
        """Reading a blank as unset must not turn into reading anything as unset."""
        with pytest.raises(ValidationError):
            LLMSettings(llm_temperature="warm")

    def test_the_shipped_example_file_declares_these_blank(self):
        """If the file stops shipping them blank this test should be revisited.

        It pins the reason the validator exists rather than the validator, so
        the two cannot drift apart silently.
        """
        from pathlib import Path

        example = Path(__file__).resolve().parents[2] / ".env.example"
        declared = {
            line.split("=", 1)[0]
            for line in example.read_text().splitlines()
            if "=" in line and not line.startswith("#") and not line.split("=", 1)[1].strip()
        }
        assert set(self.BLANK_IN_THE_FILE.values()) <= declared
