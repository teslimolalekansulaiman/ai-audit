"""A drafted taxpayer does not need the room an audit finding does.

One draft averaged twenty-nine seconds, which is most of the wait between
pressing "suggest" and seeing a form filled in. The cause was not the prompt:
the agent was bound to AUDIT_REASONING and inherited the deployment's ceiling,
and on a reasoning model that ceiling is also how long the model may think. So
a request for a dozen short fields was given eight thousand tokens of room and
spent them thinking about a fictitious company.

Two changes, and the second is the one that generalises. The agent moves to
DOCUMENT_ANALYSIS - not because drafting is document analysis, it is neither,
but because the roles exist so a deployment can keep its strongest model for
judgement about an audit, and inventing a taxpayer is as far from that as this
platform gets. And an AgentSpec may now state a ceiling, because how much room
an answer needs is a property of the task rather than of the deployment.

A ceiling, not a target. Set too tight it is a truncated call rather than a
short answer - which LLMService now retries with twice the room, so the cost of
being a little wrong here is a second call rather than an empty draft.
"""

import pytest

from app.ai.agents import AgentSpec, CaseDraftAgent, FlagHypothesisAgent
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ModelRole
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult, TokenUsage

pytestmark = pytest.mark.anyio


class Recording(LLMAdapter):
    name = "recording"

    def __init__(self) -> None:
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        return CompletionResult(text="{}", model=request.model, usage=TokenUsage(1, 1))

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0,),), model=request.model)


def service(adapter, *, ceiling: int | None = 8000):
    return LLMService(
        LLMSettings(
            llm_target="echo",
            llm_default_model="test-model",
            llm_capabilities="json_output,document_understanding",
            llm_max_output_tokens=ceiling,
        ),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


class TestTheDraftAsksForLess:
    async def test_it_does_not_inherit_the_deployments_ceiling(self):
        adapter = Recording()
        await CaseDraftAgent(service(adapter)).run(activities="41 - construction", sizes="SMALL", seed="x")
        assert adapter.requests[-1].max_output_tokens == 1500

    async def test_the_ceiling_holds_when_the_deployment_raises_its_own(self):
        """The point of declaring it on the agent: it keeps saying so."""
        adapter = Recording()
        await CaseDraftAgent(service(adapter, ceiling=64000)).run(
            activities="41 - construction", sizes="SMALL", seed="x"
        )
        assert adapter.requests[-1].max_output_tokens == 1500

    def test_it_is_no_longer_the_audit_reasoning_model(self):
        assert CaseDraftAgent.spec.role is not ModelRole.AUDIT_REASONING
        assert CaseDraftAgent.spec.role is ModelRole.SAMPLE_DRAFTING


class TestEveryOtherAgentIsUnchanged:
    """A ceiling is opt-in. An agent whose answer length depends on the case
    must go on inheriting the configured one."""

    async def test_an_agent_without_a_ceiling_inherits_the_configured_budget(self):
        adapter = Recording()
        await FlagHypothesisAgent(service(adapter)).run(
            case_id="VAT-2026-00001",
            flag_title="t",
            observation="o",
            why_flagged="w",
            records_affected=1,
            amount_affected="1",
            supporting="",
        )
        assert adapter.requests[-1].max_output_tokens == 8000

    def test_the_field_defaults_to_absent(self):
        assert FlagHypothesisAgent.spec.max_output_tokens is None

    def test_only_the_draft_declares_one(self):
        """So a future ceiling is a decision somebody made, not a default
        that spread."""
        from app.ai import agents

        declared = {
            cls.spec.name
            for cls in vars(agents).values()
            if isinstance(getattr(cls, "spec", None), AgentSpec) and cls.spec.max_output_tokens
        }
        assert declared == {"case_draft"}


class TestTheDraftHasItsOwnRole:
    """A sixth role, and the reason it is worth having one.

    The other four are audit work on a real taxpayer's material: reasoning
    about an audit, comprehending a document, answering from retrieved law,
    drafting prose an auditor signs. This one invents a fictitious company for
    a form. No taxpayer reaches it, nothing it returns is relied on, and every
    field is editable before a case exists - so it is the one workload where
    the cheapest model that returns JSON is the right model, and a role is how
    a deployment gets to say so.

    Parking it on DOCUMENT_ANALYSIS would have worked and been untrue: a
    deployment putting a long-context reader there, which is exactly what that
    role is for, would have paid for context this never uses.
    """

    def test_it_is_alone_on_the_role(self):
        from app.ai import agents
        from app.ai.agents import AgentSpec

        on_it = {
            cls.spec.name
            for cls in vars(agents).values()
            if isinstance(getattr(cls, "spec", None), AgentSpec)
            and cls.spec.role is ModelRole.SAMPLE_DRAFTING
        }
        assert on_it == {"case_draft"}

    def test_no_audit_work_moved_onto_it(self):
        """Nothing that reasons about an audit landed on the drafting role.

        The hypothesis agent has since been given a role of its own, so that it
        can be priced apart from the reasoning that produces findings. What
        matters here is unchanged: it is not on the role whose whole point is
        that nothing depends on it.
        """
        from app.ai.agents import EvidenceReviewerAgent, FlagHypothesisAgent

        assert FlagHypothesisAgent.spec.role is ModelRole.HYPOTHESIS
        assert FlagHypothesisAgent.spec.role is not ModelRole.SAMPLE_DRAFTING
        assert EvidenceReviewerAgent.spec.role is ModelRole.DOCUMENT_ANALYSIS

    def test_the_probe_covers_it(self):
        """A role nothing probes is a model nobody finds out is missing."""
        from app.llm.roles import GENERATION_ROLES

        assert ModelRole.SAMPLE_DRAFTING in GENERATION_ROLES

    def test_the_embedding_role_is_still_not_a_generation_role(self):
        from app.llm.roles import GENERATION_ROLES

        assert ModelRole.EMBEDDING not in GENERATION_ROLES


async def _widest(sweep, *, jobs: int) -> int:
    """The most jobs the sweep ever had in flight at once."""
    import asyncio

    running = 0
    peak = 0

    async def job() -> None:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1

    await sweep._in_parallel([job() for _ in range(jobs)])
    return peak


class TestTheSweepsBoundIsStated:
    """The largest phase of a round, and the number that sets how long it takes.

    Classification was measured at 76 calls averaging nineteen seconds. At six
    at a time that is thirteen waves and about four minutes, inside a round
    that has to finish before the platform's own request timeout kills it and
    throws the work away.

    Six was never measured - it was the number chosen when the sweep was the
    only concurrent thing here. Enrichment has since run twelve against the
    same gateway without a refusal, and the two never overlap, so twelve here
    is not twelve on top of anything.
    """

    def test_the_sweep_runs_as_wide_as_enrichment(self):
        from app.ai.sweep import CONCURRENCY
        from app.investigation.service import HYPOTHESIS_CONCURRENCY

        assert CONCURRENCY == HYPOTHESIS_CONCURRENCY, (
            "the sweep and enrichment are separate phases against one gateway; "
            "if one is safe at this width so is the other"
        )

    async def test_a_stage_runs_as_wide_as_the_number_says(self):
        """Which is why raising this is the way to add concurrency, and running
        two stages at once is not: that would add the same width while putting
        two writers on one session.

        Measured rather than read off the signature. It used to assert the
        default was written there, which stopped being true when a deployment
        gained a say in how many its endpoint will take - the default moved
        into the body and the width did not change. What matters is the width,
        so the width is what this counts.
        """
        from app.ai import sweep

        assert await _widest(sweep, jobs=sweep.CONCURRENCY * 2) == sweep.CONCURRENCY

    async def test_a_narrower_endpoint_lowers_it(self, monkeypatch):
        """The models served beside the application answer one at a time, and
        twelve sent there queue rather than fail."""
        from app.ai import sweep
        from app.llm.config import LLMSettings

        monkeypatch.setattr(
            sweep, "get_llm_settings", lambda: LLMSettings(llm_target="echo", llm_max_concurrency=1)
        )

        assert await _widest(sweep, jobs=6) == 1


class TestOnlyTheClassifierMoved:
    """The sweep's three stages are not the same kind of work.

    Screening an article and decomposing it into testable rules are judgement
    about what a provision requires, and stay where the judgement is. Applying
    those rules to forty register lines is not, and it is eighty per cent of
    the calls - so it is the one stage worth a faster model, and the only one
    that moved.

    What makes that trade safe here rather than everywhere: the model returns
    labels, every figure is summed in Python from the rows it named, and the
    rule reports how much of the register went unclassified. A weaker model
    shows up as a smaller population with the shortfall stated, not as a
    smaller number quietly.
    """

    def test_the_classifier_is_on_its_own_role(self):
        import inspect

        from app.ai import sweep

        # _one_pass is where the batches are actually sent; apply_criteria is
        # the loop around it that asks again for the lines nobody answered.
        assert "role=ModelRole.CLASSIFICATION" in inspect.getsource(sweep._one_pass)

    def test_the_retry_pass_uses_the_same_role(self):
        """apply_criteria calls _one_pass again for the misses, so a line asked
        about twice is asked of the same model both times - otherwise a
        register's unanswered lines would be classified by something else."""
        import inspect

        source = inspect.getsource(__import__("app.ai.sweep", fromlist=["sweep"]).apply_criteria)
        assert "_one_pass" in source
        assert "role=" not in source, "the role belongs to _one_pass, not to its caller"

    def test_screening_and_examination_still_reason(self):
        """They take the default, which is audit reasoning."""
        import inspect

        from app.ai import sweep

        assert "role: ModelRole = ModelRole.AUDIT_REASONING" in inspect.getsource(sweep._complete)
        for stage in (sweep.screen, sweep.examine):
            assert "role=ModelRole.CLASSIFICATION" not in inspect.getsource(stage)

    def test_the_new_role_is_probed_like_the_others(self):
        from app.llm.roles import GENERATION_ROLES

        assert ModelRole.CLASSIFICATION in GENERATION_ROLES
