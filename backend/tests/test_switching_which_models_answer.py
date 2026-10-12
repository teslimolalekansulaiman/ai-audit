"""Switching the models from the screen, and what the screen is allowed to say.

The choice is a name in a table and nothing else: what a name means stays in the
deployment's configuration, so this is never the place a model, an endpoint or a
credential can be set from.

Three things are checked here that nothing else would notice.

A name the deployment does not offer is refused before it is written, because a
row naming one would leave the platform refusing every model call with the
reason in a configuration file rather than on the screen that set it.

The reading is a resolution, not a repetition of configuration. That distinction
is the whole value of the screen: a deployment named a model, the settings read
it, and a constant further down the resolution order served a different one for
weeks - nothing was wrong enough to report, and reading the configuration back
would have agreed with itself.

And the cache that keeps the database off the path of a model call is written
through on a switch, so the instance that served it answers on the new models
immediately rather than at the end of a timer.
"""

import json

import pytest

from app import model_profile
from app.llm.config import LLMSettings, get_llm_settings
from app.llm.roles import ModelRole
from app.models import ModelProfileChoice

LOCAL = "On this deployment"

PROFILES = json.dumps(
    {
        # Named, and empty: the deployment's own models get a name the screen
        # can offer without their values being written down twice.
        "Hosted": {},
        LOCAL: {
            "llm_target": "openai_compatible",
            "llm_default_model": "gemma3:4b",
            "llm_capabilities": "json_output",
        },
    }
)


def settings() -> LLMSettings:
    return LLMSettings(
        llm_target="anthropic",
        anthropic_api_key="test-key-not-a-real-one",
        llm_default_model="claude-opus-5-5",
        llm_capabilities="json_output,tool_calling",
        openai_compatible_base_url="http://localhost:11434/v1",
        openai_compatible_api_key="ollama-local",
        llm_profiles=PROFILES,
    )


@pytest.fixture(autouse=True)
def _forget_between_tests(monkeypatch):
    """The cache is module state, so a test must not inherit another's choice.

    LLM_PROFILES is set on the environment rather than passed in, because that
    is where a deployment puts it and where ``choose`` checks a name against -
    the point being that a name is validated against what the deployment
    offers, not against whatever the caller happens to hold.
    """
    monkeypatch.setenv("LLM_PROFILES", PROFILES)
    # get_llm_settings is cached for the life of the process, so the first call
    # anywhere decides what every later one sees. Setting the variable is not
    # enough once another test has already asked: these passed alone and failed
    # in the suite, which is the whole argument for running the suite.
    get_llm_settings.cache_clear()
    model_profile.remember(None)
    yield
    get_llm_settings.cache_clear()
    model_profile.remember(None)


class TestTheNamedEmptyProfile:
    def test_it_resolves_what_the_deployment_configures(self):
        """Which is what lets today's models be offered as a choice without
        being copied into configuration that could drift from them."""
        configured = settings()

        named = configured.with_profile("Hosted")

        assert named.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-opus-5-5"
        assert named.model_dump() == configured.model_dump()


class TestWhatIsHeldInTheCache:
    def test_nothing_chosen_is_the_deployments_own_configuration(self):
        assert model_profile.current() is None
        assert (
            model_profile.settings_now(settings()).resolve_model(ModelRole.AUDIT_REASONING).model
            == "claude-opus-5-5"
        )

    def test_a_choice_changes_what_is_served(self):
        model_profile.remember(LOCAL)

        serving = model_profile.settings_now(settings())

        assert serving.resolve_model(ModelRole.AUDIT_REASONING).model == "gemma3:4b"

    def test_a_profile_no_longer_offered_falls_back_rather_than_refusing(self):
        """The one place carrying on beats stopping: a name removed from a
        configuration file should not take the deployment down with it."""
        model_profile.remember("a profile that was removed")

        serving = model_profile.settings_now(settings())

        assert serving.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-opus-5-5"

    def test_a_loaded_choice_is_trusted_for_a_while(self):
        model_profile.remember(LOCAL)

        assert not model_profile.stale()


@pytest.mark.anyio
class TestTheStoredChoice:
    async def test_choosing_writes_a_row_and_takes_effect_at_once(self, session):
        await model_profile.choose(session, LOCAL, by="pm@example.com")

        assert model_profile.current() == LOCAL
        rows = (await session.execute(ModelProfileChoice.__table__.select())).all()
        assert len(rows) == 1

    async def test_the_row_says_who_chose_it(self, session):
        await model_profile.choose(session, LOCAL, by="pm@example.com")

        row = (await session.execute(ModelProfileChoice.__table__.select())).one()
        assert row.chosen_by == "pm@example.com"
        assert row.profile == LOCAL

    async def test_going_back_appends_rather_than_overwrites(self, session):
        """The history is how a finding is traced to the models that produced
        it, so a switch back must not erase the switch away."""
        await model_profile.choose(session, LOCAL, by="pm@example.com")
        await model_profile.choose(session, None, by="pm@example.com")

        rows = (await session.execute(ModelProfileChoice.__table__.select())).all()
        assert len(rows) == 2
        assert model_profile.current() is None

    async def test_the_latest_row_is_what_loads(self, session):
        await model_profile.choose(session, None, by="pm@example.com")
        await model_profile.choose(session, LOCAL, by="pm@example.com")
        model_profile.remember(None)

        assert await model_profile.load(session, force=True) == LOCAL


@pytest.mark.anyio
class TestTheEndpoints:
    async def test_it_offers_what_the_deployment_configures(self, client):
        body = (await client.get("/api/llm/profiles")).json()

        assert set(body) >= {"chosen", "offered", "configured", "serving"}
        assert isinstance(body["offered"], list)

    async def test_it_reports_what_each_role_resolves_to(self, client):
        """Resolved, not repeated: the failure this is for was a configuration
        that read back correctly and served something else."""
        body = (await client.get("/api/llm/profiles")).json()

        assert body["serving"]
        assert ModelRole.AUDIT_REASONING.value in body["serving"]

    async def test_a_profile_that_sets_nothing_says_it_is_the_configured_one(self, client):
        """So the screen can drop its own row for the same thing. Two rows that
        resolve identically and behave identically is a choice nobody can read,
        and that is what it showed."""
        body = (await client.get("/api/llm/profiles")).json()

        for entry in body["offered"]:
            assert "is_the_configured_one" in entry
            if entry["name"] == "Hosted":
                assert entry["is_the_configured_one"] is True

    async def test_a_profile_that_moves_the_models_is_not(self, client):
        body = (await client.get("/api/llm/profiles")).json()

        for entry in body["offered"]:
            if entry["name"] == LOCAL:
                assert entry["is_the_configured_one"] is False

    async def test_a_name_nothing_offers_is_refused(self, client):
        response = await client.put("/api/llm/profile", json={"profile": "not on offer"})

        assert response.status_code >= 400
