"""The agent was built, deployed, and switched off by one missing word.

An auditor asked an open question and got back a wall of guard codes. Nothing
had regressed. `LLM_CAPABILITIES` named `json_output,document_understanding,
temperature`, so `tool_calling` was absent, so the chat offered no tools, so it
answered from a snapshot written before the question was read - and a small model
asked an open question from a summary reaches for figures, which is what the
guards then refused. Every layer behaved as designed and the result was
unreadable.

Three things were wrong with that, and none of them was the loop:

Nothing said the chat could not look things up. The readiness endpoint reported
conversation as available, which it was, in a form that cannot do the thing the
panel is for. An absence that is visible is a limitation; one that is silent is
the false pass rule 2 exists to prevent.

The refusal was addressed to the wrong reader. `UNSOURCED_NUMBER` and "the case
holds it as MOVEMENT, UNSTATED" are the vocabulary of the prompt that produced
the answer, which is exactly right for the model being asked again and useless to
an auditor deciding what to do next.

And it repeated itself, because the figure check walks occurrences: a number
written twice in one draft produced the same complaint twice, which reads as two
things having gone wrong. Rule 4, on the surface an auditor actually reads.

Then the switch itself. Turning it on means declaring a capability that may not
hold - a gateway that advertises the OpenAI protocol and refuses the tools
parameter, a model swapped under a config nobody revisited - and being wrong
about it used to cost every question on the panel. So a refusal costs the
looking and not the answer, which is what makes declaring it optimistically a
test rather than an outage.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from decimal import Decimal

from app.ai import chat
from app.ai.context import CaseContext, CaseFacts, DocumentFacts, EvidenceRef, Observation, RefKind, Unit
from app.ai.guards import Breach, GuardKind, GuardReport, check_numbers
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.base import LLMAdapter
from app.llm.errors import LLMRequestError
from app.llm.types import CompletionResult, EmbeddingResult

DEPLOY = pathlib.Path(__file__).resolve().parents[2] / "deploy" / "environments.sh"


def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00042",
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


class RefusesTools(LLMAdapter):
    """A model that advertises the protocol and rejects the tools parameter.

    The failure this is all about: the operator's declaration is wrong, and
    nothing below the adapter can tell them so until a call is made.
    """

    name = "refuses-tools"

    def __init__(self, answer: str = "The case stands under audit.") -> None:
        self._answer = answer
        self.calls: list = []

    async def complete(self, request) -> CompletionResult:
        self.calls.append(request)
        if request.tools:
            raise LLMRequestError("openai_compatible completion failed: tools are not supported.")
        return CompletionResult(
            text=json.dumps({"answer": self._answer, "citations": []}), model="refuses-tools"
        )

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover
        raise AssertionError("the chat does not embed")


def _service(adapter: LLMAdapter) -> LLMService:
    return LLMService(
        LLMSettings(
            llm_target="echo",
            llm_default_model="declared-model",
            llm_capabilities="json_output,tool_calling",
        ),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


class TestADeclarationThatDoesNotHold:
    async def test_the_answer_survives_a_model_that_refuses_the_tools(self):
        """Being wrong about the declaration used to cost every question.

        The call failed, `_complete` caught it, and the auditor was told there
        was no model configured - which is false, reads as an outage, and sends
        somebody looking at the wrong thing entirely.
        """
        adapter = RefusesTools()
        answer = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Where does this case stand?",
            context=_context(),
            llm=_service(adapter),
        )

        assert not answer.unanswered
        assert "under audit" in answer.body
        assert [bool(sent.tools) for sent in adapter.calls] == [True, False]

    async def test_the_refusal_is_recorded_rather_than_swallowed(self):
        """A limitation that is visible is a limitation. One that is silent is
        an answer the auditor reads as though it had been looked up."""
        answer = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Where does this case stand?",
            context=_context(),
            llm=_service(RefusesTools()),
        )

        noted = [call for call in answer.tool_calls if call.tool == "tool_calling"]
        assert len(noted) == 1
        assert not noted[0].ok
        assert "LLM_CAPABILITIES" in noted[0].error

    async def test_it_is_not_tried_a_second_time(self):
        """A model that refused the declaration will refuse it every time, and
        asking again is a second failed call for one answer."""
        adapter = RefusesTools()
        await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Where does this case stand?",
            context=_context(),
            llm=_service(adapter),
        )

        assert sum(1 for sent in adapter.calls if sent.tools) == 1

    async def test_a_model_that_answers_nothing_still_says_so(self):
        """The fallback is for a rejected declaration, not for every failure.
        Where dropping the tools does not help either, there is no model."""

        class Dead(LLMAdapter):
            name = "dead"

            async def complete(self, request):
                raise LLMRequestError("nothing is listening")

            async def embed(self, request):  # pragma: no cover
                raise AssertionError

        answer = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Where does this case stand?",
            context=_context(),
            llm=_service(Dead()),
        )

        assert answer.unanswered
        # Not "no model configured", which is what this asserted and what the
        # panel printed for two years of faults that were not that. A gateway
        # nothing is listening on is a model configured and unreachable, and
        # telling an auditor to go and configure one sends them to a setting that
        # is already correct.
        assert "no model configured" not in answer.body.lower()
        # A gateway with nothing listening is the transport case, so the auditor
        # is told the attempts were spent and that trying again is worth it -
        # which for once is real advice rather than a shrug.
        assert "could not get through" in answer.body
        assert "LLMRequestError" in answer.body


class TestOneComplaintPerCause:
    def test_a_figure_written_twice_is_one_complaint(self):
        """Rule 4, on the surface an auditor actually reads. The figure check
        walks occurrences, so the same invented number in two sentences produced
        the same sentence twice - which reads as two things having gone wrong."""
        report = check_numbers("Purchases rose 155.9 percent, and that 155.9 is the concern.", _context())

        assert len(report.breaches) == 1

    def test_two_different_figures_are_two_complaints(self):
        """Deduplication, not collapsing."""
        report = check_numbers("It quoted 155.9 and also 987654.32.", _context())

        assert len(report.breaches) == 2

    def test_merging_four_reports_does_not_double_a_shared_finding(self):
        """`check_numbers` and `check_basis` can each reach the same figure, and
        the chat merges four reports before showing one of them."""
        one = GuardReport((Breach(GuardKind.UNSOURCED_NUMBER, "detail", subject="155.9"),))

        assert len(one.merge(one).merge(one).breaches) == 1


class TestTheRefusalIsAddressedToTheAuditor:
    def test_it_carries_no_enum_names(self):
        report = check_numbers("Purchases rose 155.9 percent.", _context())
        body = chat._refused(report, looked=0, could_look=False)

        for name in (kind.value for kind in GuardKind):
            assert name not in body

    def test_it_names_the_figure_it_objected_to(self):
        """So the auditor can look and decide whether the platform missed a
        figure the case really holds, or the model reached for one it never had."""
        report = check_numbers("Purchases rose 155.9 percent.", _context())

        assert "155.9" in chat._refused(report, looked=0, could_look=False)

    def test_the_model_still_gets_the_precise_wording(self):
        """Two readers, two languages. The enum name is what the prompt that
        produced the answer uses, so the model can act on it."""
        report = check_numbers("Purchases rose 155.9 percent.", _context())

        assert "UNSOURCED_NUMBER" in report.summary()
        assert "UNSOURCED_NUMBER" not in report.explain()

    def test_a_deployment_that_cannot_look_says_which_setting(self):
        """The only part that tells an auditor whether to change something or
        ask differently."""
        report = check_numbers("Purchases rose 155.9 percent.", _context())
        body = chat._refused(report, looked=0, could_look=False)

        assert "could not look anything up" in body
        assert "tool calling" in body

    def test_a_deployment_that_could_look_is_told_something_else(self):
        """Naming a setting that is already on would send them somewhere there
        is nothing to find."""
        report = check_numbers("Purchases rose 155.9 percent.", _context())
        body = chat._refused(report, looked=0, could_look=True)

        assert "could have" in body
        assert "tool calling" not in body

    def test_having_looked_and_still_failed_is_a_third_thing(self):
        report = check_numbers("Purchases rose 155.9 percent.", _context())
        body = chat._refused(report, looked=2, could_look=True)

        assert "looked things up and still" in body


class TestTheDeploymentDeclaresIt:
    def test_every_environment_names_tool_calling(self):
        """The one word between an agent and a summary reader. Checked here
        because nothing else would notice it going missing - the platform is
        correct either way and simply does less."""
        declared = [
            line.split("=", 1)[1]
            for line in DEPLOY.read_text().splitlines()
            if line.strip().startswith("CAPABILITIES=")
        ]

        assert declared, "no environment declares any capabilities"
        for capabilities in declared:
            assert "tool_calling" in capabilities

    def test_json_output_is_still_declared_beside_it(self):
        """Every chat call asks for an object, so losing this loses the panel."""
        for line in DEPLOY.read_text().splitlines():
            if line.strip().startswith("CAPABILITIES="):
                assert "json_output" in line
