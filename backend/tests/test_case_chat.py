"""Answering questions about a case.

The interesting tests are all about what happens *around* the model, because
that is where the failure modes of a case-aware assistant actually live: not in
bad prose, but in a confident wrong figure, a citation of evidence that does not
exist, and an agreeable "yes, that's right" to a calculation that is not.
"""

import uuid
from decimal import Decimal

from app.ai import chat
from app.ai.chat import _claimed_after, _precompute, _resolvable
from app.ai.context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.ai.tools import Capability, ToolContext, tools_for


def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=None,
            period_to=None,
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        observations=(
            Observation(
                ref=EvidenceRef(RefKind.RECON, "SALES", 2),
                label="Sales reconciliation",
                statement="Declared 1500000.00 against 1543210.00 reconstructed.",
                value=Decimal("43210.00"),
                unit=Unit.MONEY,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(),
    )


class TestArithmeticIsNotLeftToTheModel:
    """The most dangerous question an auditor can ask.

    The risk is not that a model computes badly. It is that models are
    agreeable: shown a figure and asked whether it is right, one will often say
    yes. So the platform computes first, and the model is left explaining a
    difference rather than ruling on one.
    """

    async def test_a_stated_calculation_is_recomputed_before_generation(self):
        ctx = ToolContext(session=None, case_id=uuid.uuid4())
        await _precompute(ctx, "I calculated 1500000 * 0.15 and got 225000.00. Is that right?")

        assert [call.tool for call in ctx.calls] == ["check_arithmetic"]
        call = ctx.calls[0]
        assert call.ok
        assert call.result["result"] == "225000.00"
        assert call.result["matches"] is True

    async def test_a_wrong_answer_comes_back_as_a_difference_not_a_verdict(self):
        ctx = ToolContext(session=None, case_id=uuid.uuid4())
        await _precompute(ctx, "I calculated 1500000 * 0.15 and got 250000. Is that correct?")

        call = ctx.calls[0]
        assert call.result["matches"] is False
        assert call.result["difference"] == "-25000.00"

    async def test_an_invoice_number_is_not_mistaken_for_a_calculation(self):
        """A run of digits in a question is usually a reference, not a sum."""
        ctx = ToolContext(session=None, case_id=uuid.uuid4())
        await _precompute(ctx, "What is invoice INV-2025-0041 about?")
        assert ctx.calls == []

    async def test_a_question_with_no_calculation_words_is_left_alone(self):
        ctx = ToolContext(session=None, case_id=uuid.uuid4())
        await _precompute(ctx, "Show me 100 + 200 of something")
        assert ctx.calls == []

    def test_the_claimed_figure_is_read_from_the_sentence(self):
        assert _claimed_after("... and got 4,812,330.00.", 0) == "4812330.00"
        assert _claimed_after("... which equals SAR 225000", 0) == "225000"
        assert _claimed_after("... and I am not sure.", 0) is None


class TestCitationsMustResolve:
    def test_a_reference_to_this_case_is_kept(self):
        context = _context()
        assert _resolvable(["recon:SALES@r2"], context) == ("recon:SALES@r2",)

    def test_an_invented_reference_is_dropped(self):
        """Silently, and the answer still stands.

        Dropping is right rather than rejecting the whole answer: a model that
        names one reference it should not have has usually still answered the
        question, and the citation list is what the reader clicks.
        """
        context = _context()
        assert _resolvable(["recon:SALES@r2", "probe:invented@r2"], context) == ("recon:SALES@r2",)

    def test_duplicates_collapse(self):
        context = _context()
        assert _resolvable(["recon:SALES@r2", "recon:SALES@r2"], context) == ("recon:SALES@r2",)

    def test_nonsense_is_not_a_citation(self):
        assert _resolvable(["see the sales tab", 42, None], _context()) == ()


class TestChatIsReadOnly:
    def test_no_tool_available_to_chat_writes(self):
        """A conversation that can dismiss a flag can do it by accident.

        And the audit trail would record it as the auditor's own act, which is
        the part that makes it worth preventing structurally.
        """
        assert all(not tool.mutates for tool in tools_for(Capability.CHAT))

    def test_it_cannot_propose_probes(self):
        assert "run_probe" not in {tool.name for tool in tools_for(Capability.CHAT)}


class TestNoModel:
    async def test_an_empty_question_needs_no_model(self):
        answer = await chat.ask(None, case_id=uuid.uuid4(), question="   ", context=_context(), llm=None)
        assert answer.unanswered
        assert "Ask me something" in answer.body

    async def test_when_no_model_answers_it_says_so_and_points_at_the_data(self):
        """A refusal that reads as "nothing to say" would be worse than useless.

        The case data is all there in the tabs; what is absent is anything that
        can talk about it. Saying which is the difference between a broken
        feature and an unconfigured one.
        """
        from app.llm import InMemoryTraceSink, LLMService, LLMSettings
        from app.llm.adapters.echo import EchoAdapter

        service = LLMService(
            LLMSettings(llm_target="echo", llm_default_model="stand-in", llm_capabilities="json_output"),
            adapter=EchoAdapter(),
            trace_sink=InMemoryTraceSink(),
        )
        answer = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Where does this case stand?",
            context=_context(),
            llm=service,
        )
        assert answer.unanswered
        assert "no model configured" in answer.body.lower()
        assert "validation" in answer.body, "it should point at where the data actually is"
