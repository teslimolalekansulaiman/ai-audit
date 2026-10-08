"""The investigative agent.

What is worth testing here is not that the pipeline runs - it will run whatever
a model returns - but the properties that hold regardless of what comes back.
The model is the part nobody can pin down in a test; everything arranged around
it is exactly what can be.
"""

import json
import uuid
from decimal import Decimal

import pytest

from app.ai.context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.ai.investigator import VOCABULARY, Challenge, Hypothesis, StandInError, grade
from app.ai.tools import ToolCall
from app.domain.documents import DocumentKind
from app.investigation.enums import EvidenceGrade
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.echo import EchoAdapter
from app.probes.spec import ProbeField, ProbeShape


def _context(*, held: tuple[DocumentKind, ...] = ()) -> CaseContext:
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
                ref=EvidenceRef(RefKind.PROBE, "zero-rated-concentration", 3),
                label="Zero-rated sales concentrated in one customer",
                statement="One customer takes most of the zero-rated value.",
                value=Decimal("0.62"),
                unit=Unit.SHARE,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(held=held),
    )


def _tested(ok: bool = True) -> ToolCall:
    return ToolCall(
        tool="run_probe",
        arguments={"key": "export-share"},
        ok=ok,
        result={"measured": "0.62", "status": "FLAGGED"} if ok else None,
        error=None if ok else "The dataset is not held on this case.",
    )


def _hypothesis(**kwargs) -> Hypothesis:
    defaults = dict(
        explanation="The zero-rating is being applied to domestic supplies.",
        anomaly_refs=("probe:zero-rated-concentration@r3",),
        prediction="Export documentation will be missing for most of the value.",
        probe={"dataset": "SALES_REGISTER", "shape": "SHARE"},
    )
    return Hypothesis(**{**defaults, **kwargs})


class TestTheEvidenceGrade:
    """Derived from what ran, never stated by the model.

    A model asked how confident it is produces a number calibrated to nothing.
    An auditor reading it on a screen will treat it as though it were, and will
    later cite it as the reason they did not look harder. What can honestly be
    reported is which tests ran and what came back, so that is what is reported.
    """

    def test_a_hypothesis_with_no_test_is_untested_not_weak(self):
        level, reason = grade(_hypothesis(probe=None), None, _context())
        assert level is EvidenceGrade.UNTESTED
        assert "No test could be run" in reason

    def test_a_test_that_failed_to_run_is_also_untested(self):
        """The distinction that matters: nothing confirmed it either way."""
        hypothesis = _hypothesis(result=_tested(ok=False))
        level, reason = grade(hypothesis, None, _context())
        assert level is EvidenceGrade.UNTESTED
        assert "did not run" in reason

    def test_an_unexcluded_alternative_outranks_a_passed_test(self):
        """A result consistent with two explanations distinguished neither.

        This ordering is the whole point of running a challenger at all. Without
        it, a test that passed reads as confirmation when the innocent reading
        predicts exactly the same number.
        """
        hypothesis = _hypothesis(result=_tested())
        challenge = Challenge(
            alternative_explanation="The customer is a genuine exporter.",
            excluded_by_evidence=False,
        )
        level, reason = grade(hypothesis, challenge, _context())
        assert level is EvidenceGrade.CONTESTED
        assert "genuine exporter" in reason

    def test_an_excluded_alternative_leaves_the_test_standing(self):
        """Excluded, and a measurement said so. That is what closes the contest."""
        hypothesis = _hypothesis(result=_tested())
        challenge = Challenge(
            alternative_explanation="The customer is a genuine exporter.",
            excluded_by_evidence=True,
            tested=True,
        )
        level, _ = grade(hypothesis, challenge, _context())
        assert level is EvidenceGrade.SUPPORTED

    def test_an_exclusion_nothing_measured_does_not_close_it(self):
        """The same claim with no measurement behind it. An exclusion is the one
        answer that takes the contest off the screen, and the side that raised
        the alternative does not get to close it on its own word - so the
        alternative stands and the finding stays contested."""
        hypothesis = _hypothesis(result=_tested())
        challenge = Challenge(
            alternative_explanation="The customer is a genuine exporter.",
            excluded_by_evidence=True,
            tested=False,
        )
        level, reason = grade(hypothesis, challenge, _context())
        assert level is EvidenceGrade.CONTESTED
        assert "genuine exporter" in reason

    def test_the_registers_agreeing_with_themselves_is_not_corroboration(self):
        """Independence is the point of the word.

        A test run over the registers cannot corroborate a hypothesis about
        whether the registers are what is wrong.
        """
        context = _context(
            held=(
                DocumentKind.SALES_REGISTER,
                DocumentKind.PURCHASE_REGISTER,
                DocumentKind.VAT_RETURN,
            )
        )
        level, reason = grade(_hypothesis(result=_tested()), None, context)
        assert level is EvidenceGrade.SUPPORTED
        assert "No document outside them" in reason

    def test_evidence_from_outside_the_books_corroborates(self):
        context = _context(held=(DocumentKind.SALES_REGISTER, DocumentKind.BANK_STATEMENT))
        level, reason = grade(_hypothesis(result=_tested()), None, context)
        assert level is EvidenceGrade.CORROBORATED
        assert "bank statement" in reason

    def test_the_grade_is_never_a_number(self):
        """Ordinal by construction, so nothing downstream can average it."""
        assert all(isinstance(member.value, str) for member in EvidenceGrade)
        assert not any(member.value.isdigit() for member in EvidenceGrade)


class TestTheProbeVocabulary:
    """What the model may express a test in is what the engine can parse."""

    def test_it_is_rendered_from_the_engine_not_written_out(self):
        assert VOCABULARY["shapes"] == [shape.value for shape in ProbeShape]
        assert VOCABULARY["fields"] == [field.value for field in ProbeField]

    def test_the_vocabulary_reaches_no_column_the_engine_cannot_read(self):
        for name in VOCABULARY["fields"]:
            assert ProbeField(name)

    def test_the_grammar_travels_with_the_tokens(self):
        """Three lists say what the words are; the parser's own description
        says how they combine. The investigator had the lists and not the
        sentence, while chat and the probe tool had the sentence and not the
        lists."""
        from app.ai.investigator import vocabulary_prompt
        from app.investigation import coordinator
        from app.probes.spec import spec_language

        assert VOCABULARY["language"] == spec_language()
        assert coordinator.VOCABULARY is VOCABULARY
        rendered = vocabulary_prompt()
        assert rendered.endswith(spec_language())
        assert '"shapes"' in rendered
        # Prose, not a JSON string full of escaped newlines.
        assert "\\n" not in rendered


class TestTheStandInIsRefused:
    """A placeholder must never flow through as though it were reasoning."""

    async def test_the_offline_adapter_stops_the_run(self):
        from app.ai import prompts
        from app.ai.investigator import _complete

        service = LLMService(
            LLMSettings(
                llm_target="echo",
                llm_default_model="stand-in",
                llm_capabilities="json_output",
            ),
            adapter=EchoAdapter(),
            trace_sink=InMemoryTraceSink(),
        )
        with pytest.raises(StandInError) as raised:
            await _complete(
                service,
                prompts.INVESTIGATOR,
                case_ref="VAT-2026-00001",
                agent="investigator",
                fields={
                    "round_number": 1,
                    "cluster": "SALES_REGISTER",
                    "context": "{}",
                    "anomalies": "[]",
                    "vocabulary": json.dumps(VOCABULARY),
                },
            )
        assert "stand-in" in str(raised.value).lower() or "did not return JSON" in str(raised.value)


class TestWhatReachesAReport:
    """The structural version of "the AI does not decide"."""

    def test_an_agent_finding_is_not_a_finding(self):
        """Separate tables, so the two can never be confused for each other.

        A model's reading and an auditor's conclusion occupying the same row is
        the failure this design exists to prevent: once they can, something will
        eventually read one as the other.
        """
        from app.investigation.models import AgentFinding, Finding

        assert AgentFinding.__tablename__ != Finding.__tablename__
        assert not hasattr(AgentFinding, "vat_impact"), (
            "an agent finding must not carry a reportable VAT impact - pricing an issue is the auditor's act"
        )

    def test_the_only_route_out_is_a_decision(self):
        from app.investigation.models import FlagDecision

        assert hasattr(FlagDecision, "agent_finding_id")

    def test_a_finding_records_whether_anything_challenged_it(self):
        """So nothing looks adversarially tested when nothing tested it."""
        from app.investigation.models import AgentFinding

        assert hasattr(AgentFinding, "challenged")


class ScriptedAdapter:
    """A model that answers, so the pipeline around it can be exercised.

    Not a stand-in for a real model's judgement - nothing here says the
    investigator finds good issues. It says that when a model answers, the
    machinery does what it claims: the probe is executed rather than believed,
    the challenge is a separate call with its own context, and the grade comes
    from the run rather than from the reply.
    """

    name = "scripted"

    def __init__(self, replies: dict[str, dict]) -> None:
        self._replies = replies
        #: Every prompt seen, so a test can assert what a stage was and was not
        #: shown - which is the only way to check the challenger's isolation.
        self.seen: list[tuple[str, str]] = []

    async def complete(self, request):
        from app.llm.types import CompletionResult, TokenUsage

        system = request.messages[0].content
        user = request.messages[-1].content
        stage = (
            "investigator"
            if "propose a probe" in system.lower() or "'hypotheses'" in system
            else "challenger"
            if "break the hypothesis" in system.lower()
            else "adjudicator"
        )
        self.seen.append((stage, user))
        return CompletionResult(
            text=json.dumps(self._replies.get(stage, {})),
            model=request.model,
            usage=TokenUsage(1, 1),
            finish_reason="stop",
        )

    async def embed(self, request):  # pragma: no cover - unused by this pipeline
        raise NotImplementedError


def _scripted(**overrides) -> ScriptedAdapter:
    replies = {
        "investigator": {
            "hypotheses": [
                {
                    "explanation": "Zero-rating applied to domestic supplies.",
                    "anomaly_refs": ["probe:zero-rated-concentration@r3"],
                    "prediction": "Most zero-rated value goes to one counterparty.",
                    "probe": {
                        "key": "zero-rated-share",
                        "dataset": "SALES_REGISTER",
                        "shape": "SHARE",
                        "measure": "amount_excl_vat",
                        "where": [{"field": "vat_charged", "op": "eq", "value": "0"}],
                    },
                    "would_need": ["EXPORT_DOCUMENTATION"],
                }
            ]
        },
        "challenger": {
            "alternative_explanation": "The customer is a genuine exporter.",
            "unstated_assumptions": ["That no export documentation exists."],
            "excluded_by_evidence": False,
            "would_settle_it": ["EXPORT_DOCUMENTATION"],
            "contradicting": [],
        },
        "adjudicator": {
            "title": "Zero-rated sales concentrated in one customer",
            "statement": "Most zero-rated value is invoiced to a single counterparty.",
            "supporting": ["probe:zero-rated-concentration@r3"],
            "contradicting": [],
            "missing_evidence": ["EXPORT_DOCUMENTATION", "not a document kind"],
            "recommended_action": "Request the export documentation for this customer.",
        },
    }
    replies.update(overrides)
    return ScriptedAdapter(replies)


def _service(adapter) -> LLMService:
    return LLMService(
        LLMSettings(
            llm_target="echo",
            llm_default_model="scripted",
            llm_capabilities="json_output",
        ),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


class TestThePipelineWithAModelThatAnswers:
    async def test_the_challenger_never_sees_the_investigator_reasoning(self):
        """Isolation is what makes the alternative real.

        An agent shown the argument it is meant to attack writes a token
        objection and concedes it in the same continuation, because both come
        out of one prediction. The challenger gets the claim and the evidence,
        and nothing about how the claim was arrived at.
        """
        from app.ai import investigator

        adapter = _scripted()
        hypothesis = _hypothesis(result=_tested())
        await investigator._challenge(
            _service(adapter),
            _context(),
            hypothesis,
            _context().observations,
            _Round(round_number=3),
        )
        stage, prompt = adapter.seen[-1]
        assert stage == "challenger"
        assert hypothesis.explanation in prompt
        # The investigator's own framing - its list of alternatives, its
        # instruction to propose probes - is absent.
        assert "hypotheses" not in prompt
        assert "Propose at most three" not in prompt

    async def test_missing_evidence_is_reduced_to_kinds_a_request_can_carry(self):
        """Prose is not actionable; a DocumentKind populates a request item."""
        from app.ai.investigator import _document_kinds

        kinds = _document_kinds(["EXPORT_DOCUMENTATION", "not a document kind", "bank statement"], (), ())
        assert kinds == ["EXPORT_DOCUMENTATION", "BANK_STATEMENT"]

    async def test_a_citation_is_dropped_when_no_source_could_have_returned_it(self):
        """With no corpus bound there is nowhere a real citation came from.

        The finding still stands - an issue is allowed to have no citable basis.
        What it may not have is one the platform made up.
        """
        from app.ai import investigator
        from app.ai.regulation import NullRegulationSource
        from app.ai.tools import ToolContext

        adapter = _scripted(
            adjudicator={
                "title": "Zero-rated sales concentrated in one customer",
                "statement": "Most zero-rated value is invoiced to a single counterparty.",
                "regulatory_basis": "Article 33 of the VAT Implementing Regulations",
                "supporting": ["probe:zero-rated-concentration@r3"],
                "missing_evidence": [],
                "recommended_action": "Request the export documentation.",
            }
        )
        context = _context()
        finding, report = await investigator._adjudicate(
            _service(adapter),
            context,
            _hypothesis(result=_tested()),
            Challenge(alternative_explanation="", excluded_by_evidence=True),
            context.observations,
            "SALES_REGISTER",
            _Round(round_number=3),
            ToolContext(session=None, case_id=context.case.case_id),
            NullRegulationSource(),
        )
        assert finding is not None
        assert finding.regulatory_basis is None
        assert not report.clean
        assert any(breach.kind.value == "FABRICATED_CITATION" for breach in report.breaches)


class _Round:
    """Just enough of an InvestigationRound for the stages that take one."""

    def __init__(self, round_number: int) -> None:
        self.round_number = round_number
        self.id = uuid.uuid4()
