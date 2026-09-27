"""A figure quoted correctly, described as the wrong thing.

This is the failure that passes every other guard in the AI layer. The number
is genuinely in the case, the reference resolves, the citation is real - and
the sentence says the taxpayer owes six times what they owe, because
consideration and the VAT charged on it are the same token in a prompt.

The engine has always known the difference and never said it. ``Unit.MONEY``
stops at "this is in riyals", so a hypothesis' ``amount_at_stake`` - read out
of whichever pocket its signal filled, a rule's VAT impact on one question and
a gross line total on the next - entered the snapshot indistinguishable from
tax. These tests are about the vocabulary that separates them and the guard
that makes it load-bearing.
"""

import json
import uuid
from decimal import Decimal

from app.ai.context import (
    Basis,
    CaseContext,
    CaseFacts,
    EvidenceRef,
    FindingFacts,
    HypothesisFacts,
    Observation,
    RefKind,
    Unit,
    _stake_basis,
)
from app.ai.guards import GuardKind, check_basis, check_numbers
from app.llm.types import CompletionResult


def _case(**kwargs) -> CaseContext:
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
        **kwargs,
    )


def _stake(amount: str, basis: Basis = Basis.UNSTATED) -> CaseContext:
    return _case(
        hypotheses=(
            HypothesisFacts(
                ref=EvidenceRef(RefKind.HYPOTHESIS, "rule:PR-BLK-001"),
                origin="RULE_EXCEPTION",
                signal="Purchases that may not be deductible.",
                statement="The blocked expenditure is hospitality.",
                prediction="",
                state="PROPOSED",
                state_reason="Opened this round.",
                evidence_grade="",
                grade_reason="",
                amount_at_stake=Decimal(amount),
                basis=basis,
            ),
        )
    )


class TestTheFigureTheGuardExistsFor:
    """SAR 674,530 of purchases, quoted as SAR 674,530 of tax."""

    async def test_an_unstated_figure_may_not_be_called_tax(self):
        context = _stake("674530.00")

        assert check_numbers("The VAT at risk is 674,530.00.", context).clean
        report = check_basis("The VAT at risk is 674,530.00.", context)

        assert not report.clean
        assert report.breaches[0].kind is GuardKind.UNSTATED_BASIS
        assert "674,530.00" in report.breaches[0].detail

    async def test_the_same_figure_described_as_the_case_describes_it_passes(self):
        context = _stake("674530.00")

        assert check_basis("674,530.00 of purchases is at stake on this question.", context).clean

    async def test_a_figure_the_case_states_as_tax_may_be_called_tax(self):
        context = _stake("674530.00", Basis.TAX)

        assert check_basis("The VAT at risk is 674,530.00.", context).clean

    async def test_a_finding_separates_the_two_so_both_are_sayable(self):
        """The reason a finding can be quoted safely and a hypothesis cannot.

        A finding carries ``amount`` and ``vat_impact`` as two columns, so the
        snapshot knows which is which without anyone having to work it out.
        """
        context = _case(
            findings=(
                FindingFacts(
                    ref=EvidenceRef(RefKind.FINDING, str(uuid.uuid4())),
                    title="Input tax on blocked expenditure",
                    statement="Hospitality, recovered in full.",
                    amount=Decimal("674530.00"),
                    vat_impact=Decimal("101179.50"),
                    regulatory_reference="",
                    round_number=1,
                ),
            )
        )

        assert check_basis("The VAT is 101,179.50 on 674,530.00 of purchases.", context).clean
        assert not check_basis("The VAT is 674,530.00.", context).clean


class TestTheGuardIsNotSoBluntItGetsTurnedOff:
    """A guard that rejects ordinary sentences is a guard somebody disables.

    Every one of these states a base figure in a sentence that mentions the tax,
    which is how VAT prose reads, and none of them is a claim that the figure is
    the tax.
    """

    async def test_a_figure_off_the_return_is_not_a_figure_of_tax(self):
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.RULE, "VR-001", 1),
                    label="Return check",
                    statement="",
                    value=Decimal("1"),
                    unit=Unit.COUNT,
                    detail={"amount_affected": "1500000.00"},
                ),
            )
        )

        for sentence in (
            "The VAT return declares 1,500,000.00 of standard-rated sales.",
            "The VAT return is 1,500,000.00 at box 1.",
            "VAT was charged on invoices totalling 1,500,000.00.",
        ):
            assert check_basis(sentence, context).clean, sentence

    async def test_a_rate_is_not_an_amount(self):
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.PROBE, "p", 1),
                    label="Probe",
                    statement="",
                    value=Decimal("15"),
                    unit=Unit.MONEY,
                ),
            )
        )

        assert check_basis("VAT is 15% in the Kingdom.", context).clean

    async def test_a_figure_the_case_does_not_hold_is_left_to_the_number_guard(self):
        """One thing went wrong, and the auditor is told about it once."""
        context = _stake("674530.00")

        assert check_basis("The VAT at risk is 999,999.00.", context).clean
        assert not check_numbers("The VAT at risk is 999,999.00.", context).clean


class TestWhatTheSnapshotSaysEachFigureMeasures:
    async def test_a_reconciliation_residual_is_a_movement_and_not_tax(self):
        """True of every bridge, whatever its two sides measure.

        A bridge comparing two VAT control totals still leaves a difference,
        and a difference is not a liability until somebody explains it.
        """
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.RECON, "SALES", 2),
                    label="Sales reconciliation",
                    statement="",
                    value=Decimal("43210.00"),
                    unit=Unit.MONEY,
                    basis=Basis.MOVEMENT,
                    detail={"unexplained": "43210.00"},
                    detail_basis={"unexplained": Basis.MOVEMENT},
                ),
            )
        )

        assert context.bases()["43210.00"] == frozenset({Basis.MOVEMENT})
        assert not check_basis("That leaves VAT of 43,210.00.", context).clean

    async def test_a_rules_vat_impact_is_the_one_figure_it_states_the_meaning_of(self):
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.RULE, "PR-BLK-001", 1),
                    label="Blocked expenditure",
                    statement="",
                    value=Decimal("60"),
                    unit=Unit.COUNT,
                    detail={"amount_affected": "674530.00", "vat_impact": "101179.50"},
                    detail_basis={"vat_impact": Basis.TAX},
                ),
            )
        )
        bases = context.bases()

        assert bases["101179.50"] == frozenset({Basis.TAX})
        assert bases["674530.00"] == frozenset({Basis.UNSTATED})

    async def test_a_composite_detail_value_lends_its_basis_to_nothing(self):
        """A basis names what one number measures.

        Spreading a key's basis across every figure inside a sentence would
        attribute it to numbers it was never about, and the direction that gets
        wrong is the dangerous one.
        """
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.RULE, "X", 1),
                    label="",
                    statement="",
                    detail={"vat_impact": "101179.50 on 674530.00 of purchases"},
                    detail_basis={"vat_impact": Basis.TAX},
                ),
            )
        )

        assert context.bases() == {}

    async def test_a_probe_that_summed_money_still_says_it_does_not_know(self):
        """A shape says money; nothing in a probe spec says tax or base."""
        context = _case(
            observations=(
                Observation(
                    ref=EvidenceRef(RefKind.PROBE, "zero-rated-total", 1),
                    label="Zero-rated total",
                    statement="",
                    value=Decimal("2400000.00"),
                    unit=Unit.MONEY,
                ),
            )
        )

        assert context.bases()["2400000.00"] == frozenset({Basis.UNSTATED})


class TestWhichPocketAHypothesisFigureCameOutOf:
    """Read back from the signal's own detail, because that is where it was
    taken from. A figure with no pocket behind it, or two pockets that do not
    agree, is UNSTATED - which is what ambiguous means here."""

    async def test_a_vat_impact_is_carried_through_as_tax(self):
        assert _stake_basis(Decimal("101179.50"), {"vat_impact": "101179.50"}) is Basis.TAX

    async def test_a_gross_total_states_nothing_because_the_rule_states_nothing(self):
        assert _stake_basis(Decimal("674530.00"), {"amount_affected": "674530.00"}) is Basis.UNSTATED

    async def test_a_residual_is_a_movement(self):
        assert _stake_basis(Decimal("43210.00"), {"unexplained": "43210.00"}) is Basis.MOVEMENT

    async def test_two_pockets_holding_the_same_figure_have_to_agree(self):
        detail = {"vat_impact": "674530.00", "amount_affected": "674530.00"}

        assert _stake_basis(Decimal("674530.00"), detail) is Basis.UNSTATED

    async def test_a_figure_no_pocket_holds_states_nothing(self):
        assert _stake_basis(Decimal("5.00"), {"vat_impact": "101179.50"}) is Basis.UNSTATED

    async def test_no_figure_states_nothing(self):
        assert _stake_basis(None, {"vat_impact": "101179.50"}) is Basis.UNSTATED


def _service():
    from app.llm import InMemoryTraceSink, LLMService, LLMSettings
    from app.llm.adapters.echo import EchoAdapter

    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="stand-in", llm_capabilities="json_output"),
        adapter=EchoAdapter(),
        trace_sink=InMemoryTraceSink(),
    )


def _reply(payload: dict) -> CompletionResult:
    """One model reply carrying an answer and no tool request."""
    return CompletionResult(text=json.dumps(payload), model="test-model")


class TestAndThatGuardIsLoadBearing:
    """A check nobody calls is a check that does not exist.

    This one is only worth writing because a conversational answer is read and
    acted on exactly as a finding is, so it has to sit on the path an auditor's
    question actually takes.
    """

    async def test_an_answer_that_calls_it_tax_is_not_shown_to_the_auditor(self, monkeypatch):
        from app.ai import chat

        # A result rather than a parsed object, because that is what the model
        # returns now that a reply may be a request to look something up instead
        # of an answer. The stand-in speaks the same language as the real one.
        async def _answer(*args, correction="", **kwargs):
            return _reply({"answer": "The VAT at risk is 674,530.00.", "citations": []})

        monkeypatch.setattr(chat, "_complete", _answer)
        result = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="How much VAT is at risk on the blocked purchases?",
            context=_stake("674530.00"),
            llm=_service(),
        )

        assert result.unanswered
        assert "674,530.00" in result.body
        assert "674,530.00 of tax" not in result.body

    async def test_it_gets_one_attempt_to_say_it_differently(self, monkeypatch):
        """Named, because "you described that wrongly" tells a model nothing it
        can act on and it will reach for the same sentence again."""
        from app.ai import chat

        seen = []

        async def _answer(*args, correction="", **kwargs):
            seen.append(correction)
            if not correction:
                return _reply({"answer": "The VAT at risk is 674,530.00.", "citations": []})
            return _reply({"answer": "674,530.00 of purchases is at stake; the case does not state the tax."})

        monkeypatch.setattr(chat, "_complete", _answer)
        result = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="How much VAT is at risk?",
            context=_stake("674530.00"),
            llm=_service(),
        )

        assert not result.unanswered
        assert "674,530.00 of purchases" in result.body
        assert "674,530.00" in seen[1]

    async def test_it_also_sits_on_the_path_a_finding_takes(self):
        """The stronger case of the two.

        A conversational answer is read by one auditor; a finding becomes a
        letter to the taxpayer, and "runs every applicable check" is a promise
        that has to include this one or it is a list somebody will forget to
        extend.
        """
        from app.ai.guards import check_generated

        context = _stake("674530.00")

        assert not check_generated({"statement": "The VAT at risk is 674,530.00."}, context).clean
        assert check_generated({"statement": "674,530.00 of purchases is at stake."}, context).clean

    async def test_a_serialised_field_name_is_not_a_sentence_about_tax(self):
        """Generated output is checked as JSON, and its keys are not prose."""
        from app.ai.guards import check_generated

        context = _stake("674530.00")

        assert check_generated({"vat_impact": "674530.00"}, context).clean
        assert check_generated({"tax": "674530.00"}, context).clean

    async def test_every_reference_kind_is_examined(self):
        """The pattern is built from the vocabulary, not typed out beside it.

        A pattern listing six kinds while the enum holds nine does not reject
        the other three - it never looks at them, which is how an unresolvable
        reference reaches an auditor looking exactly like a citation.
        """
        from app.ai.guards import _REF

        for kind in RefKind:
            assert _REF.search(f"{kind.value}:SOME-KEY@r2"), kind
