"""A deployment may offer more than one set of models and be switched between.

The platform has always been able to run on models served next to it - the
sidecar exists and an environment ships on it - but choosing between that and a
hosted service meant a redeploy. A profile is that choice made at runtime: a
named overlay on the configured generation setup, selecting a target and the
models serving each role.

Four properties hold it together, and three of them are about what a profile
cannot do.

The first is that it changes nothing until something is chosen. A deployment
that defines no profile, or chooses none, resolves exactly what its environment
says - which is what makes this safe to ship ahead of anything that uses it.

Then the two it must never reach. Embeddings are bound to the corpus they
produced, so a profile that moved them would strand every vector and leave
retrieval returning nothing while every component reported healthy. And a
credential does not belong in a configuration a stored choice selects; every
endpoint a deployment offers is configured in the environment as it always was,
keys included, and a profile only says which of them to use.

The fourth is that a name nothing defines is refused rather than ignored. A
deployment answering on its environment while the screen names a profile is a
configuration nobody can read off the system, and a finding carries no note of
which it was.
"""

import json

import pytest

from app.llm.adapters import build_adapter
from app.llm.config import LLMSettings, LLMTarget
from app.llm.errors import LLMConfigurationError
from app.llm.roles import GENERATION_ROLES, ModelRole

LOCAL = "on this deployment"

HOSTED = {
    "llm_target": "anthropic",
    "anthropic_api_key": "test-key-not-a-real-one",
    "llm_default_model": "claude-opus-5-5",
    "llm_capabilities": "json_output,document_understanding,tool_calling",
    "llm_role_classification_model": "claude-haiku-5-5",
    "llm_embedding_model": "an-embedding-model",
    # The other endpoint, configured beside it rather than instead of it: both
    # are reachable and the profile only decides which is used.
    "openai_compatible_base_url": "http://localhost:11434/v1",
    "openai_compatible_api_key": "ollama-local",
}

SERVED_HERE = {
    "llm_target": "openai_compatible",
    "llm_default_model": "gemma3:4b",
    # Narrower on purpose: a smaller model does not do what the hosted one
    # does, and declaring otherwise is how a swap turns every call into an
    # error or an unparseable answer.
    "llm_capabilities": "json_output",
    # Cleared, so every role falls to this profile's own default.
    "llm_role_classification_model": "",
}


def settings(**extra) -> LLMSettings:
    return LLMSettings(**{**HOSTED, **extra})


def with_profiles(**profiles) -> LLMSettings:
    return settings(llm_profiles=json.dumps(profiles))


class TestNothingChangesUntilSomethingIsChosen:
    def test_a_deployment_with_no_profiles_offers_none(self):
        assert settings().profiles() == {}

    def test_choosing_none_resolves_what_the_environment_says(self):
        configured = settings()

        chosen = configured.with_profile(None)

        assert chosen is configured
        for role in GENERATION_ROLES:
            assert chosen.resolve_model(role).model == configured.resolve_model(role).model

    def test_defining_a_profile_does_not_apply_it(self):
        """Offered is not selected. The deployment goes on as it was until
        somebody picks, which is what makes this safe to ship first."""
        offered = with_profiles(**{LOCAL: SERVED_HERE})

        assert LOCAL in offered.profiles()
        assert offered.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-opus-5-5"


class TestWhatAProfileChanges:
    def test_the_models_move_with_the_target(self):
        chosen = with_profiles(**{LOCAL: SERVED_HERE}).with_profile(LOCAL)

        assert chosen.resolve_model(ModelRole.AUDIT_REASONING).model == "gemma3:4b"
        assert chosen.resolve_model(ModelRole.CLASSIFICATION).model == "gemma3:4b"

    def test_the_target_is_read_as_one_and_not_as_text(self):
        """The adapter factory compares identities. Written in untouched, a
        target stayed a plain string, every comparison missed, and the
        deployment quietly built an adapter nobody chose."""
        chosen = with_profiles(**{LOCAL: SERVED_HERE}).with_profile(LOCAL)

        assert chosen.llm_target is LLMTarget.OPENAI_COMPATIBLE
        assert build_adapter(chosen).name != build_adapter(settings()).name

    def test_capabilities_travel_with_it(self):
        """A smaller model does not do what the hosted one does, and a
        capability declared against one that cannot is an error on every call
        rather than a quieter answer."""
        chosen = with_profiles(**{LOCAL: SERVED_HERE}).with_profile(LOCAL)

        assert "tool_calling" not in chosen.resolve_model(ModelRole.CASE_CHAT).capabilities

    def test_the_deployment_it_was_taken_from_is_unchanged(self):
        offered = with_profiles(**{LOCAL: SERVED_HERE})

        offered.with_profile(LOCAL)

        assert offered.llm_target is LLMTarget.ANTHROPIC


class TestWhatAProfileMayNotReach:
    @pytest.mark.parametrize("field", ["anthropic_api_key", "openai_compatible_api_key", "humain_api_key"])
    def test_it_cannot_carry_a_credential(self, field):
        """Every endpoint a deployment offers is configured in the environment,
        keys included; a profile says which of them to use and nothing more."""
        offered = with_profiles(**{LOCAL: {**SERVED_HERE, field: "sk-not-a-real-key"}})

        with pytest.raises(LLMConfigurationError, match="credential belongs in the environment"):
            offered.profiles()

    def test_the_embeddings_may_move_but_only_as_a_set(self):
        """They were forbidden outright, and the ban was the wrong shape:
        generation served here while retrieval calls a hosted service is not
        local. They move together because the throughput settings are
        properties of the endpoint - see
        test_retrieval_stays_where_the_vectors_are for the whole rule."""
        partial = {**SERVED_HERE, "llm_embedding_batch_size": 64}

        with pytest.raises(LLMConfigurationError, match="without naming the model"):
            with_profiles(**{LOCAL: partial}).profiles()

    def test_the_embedding_role_has_no_model_field_of_its_own(self):
        """It is served by the embedding settings, not by a role override."""
        assert "llm_role_embedding_model" not in LLMSettings.PROFILE_FIELDS

    def test_every_generation_role_can_be_named(self):
        """A role a profile cannot name is a role that does not move with it -
        which would leave a switched deployment calling the model it left."""
        for role in GENERATION_ROLES:
            assert f"llm_role_{role.name.lower()}_model" in LLMSettings.GENERATION_FIELDS


class TestANameNothingDefines:
    def test_it_is_refused_rather_than_ignored(self):
        offered = with_profiles(**{LOCAL: SERVED_HERE})

        with pytest.raises(LLMConfigurationError, match="No profile named"):
            offered.with_profile("a name nobody configured")

    def test_the_refusal_says_what_is_on_offer(self):
        offered = with_profiles(**{LOCAL: SERVED_HERE})

        with pytest.raises(LLMConfigurationError, match=LOCAL):
            offered.with_profile("something else")

    def test_a_profile_that_is_not_an_object_is_refused(self):
        offered = settings(llm_profiles=json.dumps({LOCAL: "gemma3:4b"}))

        with pytest.raises(LLMConfigurationError, match="must be a JSON object"):
            offered.profiles()
