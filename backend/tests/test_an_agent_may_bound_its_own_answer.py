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
        """The reasoning that produces findings stays where it was."""
        from app.ai.agents import EvidenceReviewerAgent, FlagHypothesisAgent

        assert FlagHypothesisAgent.spec.role is ModelRole.AUDIT_REASONING
        assert EvidenceReviewerAgent.spec.role is ModelRole.DOCUMENT_ANALYSIS

    def test_the_probe_covers_it(self):
        """A role nothing probes is a model nobody finds out is missing."""
        from app.llm.roles import GENERATION_ROLES

        assert ModelRole.SAMPLE_DRAFTING in GENERATION_ROLES

    def test_the_embedding_role_is_still_not_a_generation_role(self):
        from app.llm.roles import GENERATION_ROLES

        assert ModelRole.EMBEDDING not in GENERATION_ROLES
