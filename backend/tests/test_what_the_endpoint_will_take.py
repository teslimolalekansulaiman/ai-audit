"""How many calls at once is a property of the endpoint, not of the work.

Each place that runs model calls in parallel reasoned about its own number: the
sweep screens twelve batches together because they are independent of one
another, the basis lookups go four at a time because they are not. That
reasoning does not change when the models move.

What changes is how many the endpoint will take. The models served beside the
application answer one request at a time, and twelve sent at once do not fail
there - eleven queue, and the round takes as long as the queue rather than as
long as the model. Which reads as the local models being slow, when it is the
deployment asking for a parallelism they never had.

So a profile may name a ceiling, and it is a ceiling rather than a setting of
the number: unset, every caller runs at the figure it reasoned about, and this
file's first job is to prove that nothing moved for the deployments that name
nothing.
"""

import json

from app.llm.config import LLMSettings

LOCAL = "On this deployment"


def settings(**extra) -> LLMSettings:
    return LLMSettings(llm_target="echo", llm_default_model="offline-test-model", **extra)


class TestWhereNothingIsNamed:
    def test_the_number_the_work_asked_for_is_the_number_it_gets(self):
        free = settings()

        assert free.at_most(12) == 12
        assert free.at_most(4) == 4
        assert free.at_most(1) == 1

    def test_a_ceiling_of_zero_is_no_ceiling(self):
        """Zero is how a deployment says "whatever the work wants", and it is
        the default, so adding this changed nothing anywhere."""
        assert settings(llm_max_concurrency=0).at_most(12) == 12


class TestWhereAnEndpointIsNarrower:
    def test_it_lowers_what_the_work_asked_for(self):
        capped = settings(llm_max_concurrency=1)

        assert capped.at_most(12) == 1
        assert capped.at_most(4) == 1

    def test_it_never_raises_it(self):
        """A ceiling is not a target. Work that reasoned its way to four does
        not become sixteen because the endpoint could take sixteen."""
        roomy = settings(llm_max_concurrency=16)

        assert roomy.at_most(4) == 4

    def test_it_never_reaches_zero(self):
        """A ceiling that stopped the work would be a deployment that answers
        nothing, which is worse than a slow one."""
        assert settings(llm_max_concurrency=1).at_most(1) == 1
        assert settings(llm_max_concurrency=-5).at_most(12) == 12


class TestItTravelsWithTheModels:
    def test_a_profile_may_name_it(self):
        """Because it describes the endpoint the profile moves to, and moving
        the models without it is what made the local ones look slow."""
        assert "llm_max_concurrency" in LLMSettings.PROFILE_FIELDS
        assert "llm_max_concurrency" in LLMSettings.GENERATION_FIELDS

    def test_choosing_the_local_models_lowers_it(self):
        configured = settings(
            llm_profiles=json.dumps(
                {
                    "Hosted": {},
                    LOCAL: {
                        "llm_target": "openai_compatible",
                        "llm_default_model": "gemma3:4b",
                        "llm_max_concurrency": 1,
                    },
                }
            ),
            openai_compatible_base_url="http://localhost:11434/v1",
            openai_compatible_api_key="ollama-local",
        )

        assert configured.at_most(12) == 12
        assert configured.with_profile(LOCAL).at_most(12) == 1
        # And the deployment it was taken from is untouched.
        assert configured.with_profile("Hosted").at_most(12) == 12


class TestEveryPlaceThatRunsInParallelAsks:
    """A site that kept its own constant would queue twelve deep regardless."""

    def test_the_sweep_asks(self):
        import inspect

        from app.ai import sweep

        assert "at_most" in inspect.getsource(sweep._in_parallel)

    def test_the_hypotheses_ask(self):
        import inspect

        from app.investigation import service

        assert "at_most(HYPOTHESIS_CONCURRENCY)" in inspect.getsource(service)

    def test_the_basis_lookups_ask(self):
        import inspect

        from app.investigation import basis_service

        assert "at_most(CONCURRENCY)" in inspect.getsource(basis_service)
