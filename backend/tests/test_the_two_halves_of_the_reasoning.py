"""Proposing an explanation and arguing against one are priced apart.

They shared AUDIT_REASONING, which made them one decision: a deployment could
not put the cheaper half on a cheaper model without taking the findings with it.
Now each has a role, and the settings, the agents and the deploy all have to
agree about which - a role that exists in one of the three and not the others is
a model nobody can set.

The second half of this file is about a bug those roles uncovered. The model a
deployment names is read from several places in order, and the built-in default
sat above LLM_DEFAULT_MODEL - so on the Anthropic target a deployment's
GENERATION_MODEL was rendered into the service, read by the settings, and lost
to a constant. The value was never wrong and never reported; it simply did not
arrive, which is the kind of failure this repository exists to make visible.
"""

import pathlib
import re

from app.ai.agents import FlagHypothesisAgent
from app.llm.config import LLMSettings
from app.llm.roles import GENERATION_ROLES, ModelRole

DEPLOY = pathlib.Path(__file__).resolve().parents[2] / "deploy"
BASE = {
    "llm_target": "anthropic",
    "anthropic_api_key": "test-key-not-a-real-one",
    "llm_capabilities": "json_output,document_understanding,tool_calling",
}


class TestEachHalfHasARoleOfItsOwn:
    def test_they_are_no_longer_the_same_role(self):
        assert ModelRole.HYPOTHESIS is not ModelRole.CHALLENGE
        assert ModelRole.HYPOTHESIS is not ModelRole.AUDIT_REASONING
        assert ModelRole.CHALLENGE is not ModelRole.AUDIT_REASONING

    def test_both_produce_text_and_so_are_generation_roles(self):
        assert ModelRole.HYPOTHESIS in GENERATION_ROLES
        assert ModelRole.CHALLENGE in GENERATION_ROLES

    def test_the_agent_that_proposes_asks_for_the_proposing_role(self):
        assert FlagHypothesisAgent.spec.role is ModelRole.HYPOTHESIS

    def test_each_resolves_to_the_model_named_for_it(self):
        settings = LLMSettings(
            **BASE,
            llm_default_model="claude-opus-5-5",
            llm_role_hypothesis_model="claude-sonnet-5-5",
            llm_role_challenge_model="claude-haiku-5-5",
        )

        assert settings.resolve_model(ModelRole.HYPOTHESIS).model == "claude-sonnet-5-5"
        assert settings.resolve_model(ModelRole.CHALLENGE).model == "claude-haiku-5-5"
        # And the reasoning they were split out of is untouched.
        assert settings.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-opus-5-5"

    def test_unset_they_follow_the_default_like_every_other_role(self):
        settings = LLMSettings(**BASE, llm_default_model="claude-opus-5-5")

        assert settings.resolve_model(ModelRole.HYPOTHESIS).model == "claude-opus-5-5"
        assert settings.resolve_model(ModelRole.CHALLENGE).model == "claude-opus-5-5"


class TestTheDeployCanActuallySetThem:
    """A role the settings know and the deploy cannot reach is not settable.

    This is the failure the per-role variables had before: they were read by the
    settings and never reached the service, so naming one computed a value and
    threw it away.
    """

    def test_every_generation_role_is_rendered_into_the_service(self):
        rendered = (DEPLOY / "render-and-deploy.sh").read_text()

        for role in GENERATION_ROLES:
            assert f"LLM_ROLE_{role.value}" in rendered, f"{role.value} never reaches the service"

    def test_the_new_variables_are_threaded_through_the_build(self):
        submitted = (DEPLOY / "deploy.sh").read_text()
        build = (DEPLOY / "cloudbuild.sidecar.yaml").read_text()

        for name in ("HYPOTHESIS_MODEL", "CHALLENGE_MODEL"):
            assert f"_{name}=${{{name}}}" in submitted, f"{name} is not submitted"
            assert f"  _{name}:" in build, f"{name} has no substitution"
            assert f"'{name}=${{_{name}}}'" in build, f"{name} never reaches the renderer"

    def test_every_environment_declares_them_rather_than_inheriting(self):
        """Blank has to be deliberate here: a variable passed empty replaces a
        build's default rather than falling back to it."""
        body = (DEPLOY / "environments.sh").read_text()
        blocks = re.findall(r"^  [a-z]+\)$", body, re.M)

        for name in ("HYPOTHESIS_MODEL", "CHALLENGE_MODEL"):
            assert len(re.findall(rf"^    {name}=", body, re.M)) == len(blocks), (
                f"{name} is not declared in every environment"
            )


class TestADefaultDoesNotOutrankASetting:
    """The bug the split uncovered, and the order that settles it."""

    def test_a_named_default_model_is_what_serves_an_unset_role(self):
        settings = LLMSettings(**BASE, llm_default_model="claude-opus-5-5")

        assert settings.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-opus-5-5"

    def test_the_built_in_default_still_serves_a_deployment_that_names_nothing(self):
        """A key alone is enough to start, which is what the default is for."""
        assert LLMSettings(**BASE).resolve_model(ModelRole.AUDIT_REASONING).model

    def test_a_model_named_on_the_target_outranks_the_default_model(self):
        settings = LLMSettings(
            **BASE, llm_default_model="claude-opus-5-5", anthropic_model="claude-sonnet-5-5"
        )

        assert settings.resolve_model(ModelRole.AUDIT_REASONING).model == "claude-sonnet-5-5"

    def test_a_role_of_its_own_outranks_both(self):
        settings = LLMSettings(
            **BASE,
            llm_default_model="claude-opus-5-5",
            anthropic_model="claude-sonnet-5-5",
            llm_role_challenge_model="claude-haiku-5-5",
        )

        assert settings.resolve_model(ModelRole.CHALLENGE).model == "claude-haiku-5-5"
