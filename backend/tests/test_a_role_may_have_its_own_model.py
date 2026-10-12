"""The five roles, finally able to be served by five models.

The split has been in the settings since they were written: resolve_model reads
a role override, then the role's own variable, then the platform model, then
the default. Nothing used it, and the agent documentation put that down to
nobody having made the decision.

It was not a decision. The per-role variables never reached the service - the
deployment sent LLM_DEFAULT_MODEL and LLM_EMBEDDING_MODEL and nothing else - so
naming a model for reading computed a value and threw it away, silently, with
every role still resolving to the default and no way to tell from the outside
that the setting had done nothing.

These tests hold the resolution. The wire itself is shell and yaml and no test
here can reach it; what it can do is fail if the names these variables are read
under ever drift from the names the deployment sets.
"""

import pytest

from app.llm import LLMSettings, ModelRole

#: What the deployment sets, and what the settings read it as. The deploy path
#: writes the left column; config.py names the right. A rename on either side
#: without the other is a model silently not applied, which is the failure this
#: pairing exists to catch.
WIRED = {
    ModelRole.AUDIT_REASONING: "LLM_ROLE_AUDIT_REASONING_MODEL",
    ModelRole.DOCUMENT_ANALYSIS: "LLM_ROLE_DOCUMENT_ANALYSIS_MODEL",
    ModelRole.RAG_GENERATION: "LLM_ROLE_RAG_GENERATION_MODEL",
    ModelRole.REPORT_GENERATION: "LLM_ROLE_REPORT_GENERATION_MODEL",
    ModelRole.SAMPLE_DRAFTING: "LLM_ROLE_SAMPLE_DRAFTING_MODEL",
    ModelRole.CLASSIFICATION: "LLM_ROLE_CLASSIFICATION_MODEL",
    ModelRole.TRANSLATION: "LLM_ROLE_TRANSLATION_MODEL",
}

BASE = {"llm_target": "echo", "llm_default_model": "the-default"}


class TestOneRoleMoves:
    @pytest.mark.parametrize(("role", "variable"), list(WIRED.items()))
    def test_a_role_takes_the_model_its_variable_names(self, role, variable, monkeypatch):
        monkeypatch.setenv(variable, "its-own-model")
        assert LLMSettings(**BASE).resolve_model(role).model == "its-own-model"

    @pytest.mark.parametrize(("role", "variable"), list(WIRED.items()))
    def test_and_the_others_do_not_follow_it(self, role, variable, monkeypatch):
        """The whole point: a cheaper model on reading must not reach the
        reasoning that produces findings."""
        monkeypatch.setenv(variable, "its-own-model")
        settings = LLMSettings(**BASE)
        for other in WIRED:
            if other is not role:
                assert settings.resolve_model(other).model == "the-default"


class TestBlankIsNotAValue:
    """Every one of these ships empty, and empty must mean 'the default'."""

    @pytest.mark.parametrize("variable", sorted(WIRED.values()))
    def test_an_empty_variable_falls_through(self, variable, monkeypatch):
        monkeypatch.setenv(variable, "")
        settings = LLMSettings(**BASE)
        assert all(settings.resolve_model(role).model == "the-default" for role in WIRED)

    def test_unset_is_the_same_as_empty(self):
        settings = LLMSettings(**BASE)
        assert all(settings.resolve_model(role).model == "the-default" for role in WIRED)


class TestTheDeploymentSetsWhatTheSettingsRead:
    """The names on both sides of the wire, compared.

    Shell cannot be exercised from here, but a rename can still be caught: the
    service definition names these variables in one place, and this is the
    other.
    """

    def test_every_role_variable_reaches_the_service(self):
        import pathlib

        definition = (
            pathlib.Path(__file__).resolve().parents[2] / "deploy" / "render-and-deploy.sh"
        ).read_text()
        missing = [name for name in WIRED.values() if f"name: {name}" not in definition]
        assert not missing, f"read by the settings, never sent by the deployment: {missing}"

    def test_the_embedding_model_is_wired_the_same_way(self):
        import pathlib

        definition = (
            pathlib.Path(__file__).resolve().parents[2] / "deploy" / "render-and-deploy.sh"
        ).read_text()
        assert "name: LLM_EMBEDDING_MODEL" in definition
