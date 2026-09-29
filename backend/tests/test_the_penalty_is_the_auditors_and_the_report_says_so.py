"""The penalty on an audit report, and the one thing it must never become.

Nothing in this platform computes a penalty. The Law sets a ceiling, the amount
follows a published classification of violations, and the decision belongs to a
process this platform is not part of. A figure this engine derived would be a
number nobody is entitled to, and a number in a draft is a number that gets
quoted - which is why there was deliberately no amount column anywhere.

What the report now carries is a different thing: what the auditor typed, with
the reason they gave, on the screen that generates it. A recorded human
decision, the same kind of fact as the treatment and the basis stored beside a
determination. The platform proposes none, suggests none, and checks none
against a schedule it does not hold.

So what is tested here is the difference. The engine asks, keeps what it was
told, and refuses only the shapes that would put something self-contradictory in
front of a taxpayer - never the figure itself, because there is nothing here
entitled to judge it.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import PenaltyPosition
from app.investigation.report import _penalty_text, check_penalty


def complaint(position, amount=None, reason="") -> str:
    return check_penalty(position, amount, reason)


class TestWhatAReferredPenaltyNeeds:
    def test_an_amount_and_a_reason_are_enough(self):
        assert not complaint(PenaltyPosition.REFERRED, Decimal("50000.00"), "Records not produced.")

    def test_referred_with_no_amount_is_refused(self):
        """The report would say a penalty was referred and name none, which is a
        sentence the taxpayer cannot answer."""
        assert "needs the amount" in complaint(PenaltyPosition.REFERRED, None, "Records not produced.")

    def test_referred_with_no_reason_is_refused(self):
        """A figure with no account of where it came from reads as the
        platform's, and the platform worked nothing out."""
        assert "needs the reason" in complaint(PenaltyPosition.REFERRED, Decimal("50000.00"), "")

    def test_a_reason_of_whitespace_is_not_a_reason(self):
        assert "needs the reason" in complaint(PenaltyPosition.REFERRED, Decimal("1.00"), "   ")

    @pytest.mark.parametrize("amount", ["0.00", "-1.00", "-50000.00"])
    def test_an_amount_at_or_below_zero_is_refused(self, amount):
        assert "above zero" in complaint(PenaltyPosition.REFERRED, Decimal(amount), "A reason.")


class TestWhatTheOtherPositionsAllow:
    @pytest.mark.parametrize("position", [PenaltyPosition.NOT_APPLICABLE, PenaltyPosition.TO_BE_DETERMINED])
    def test_no_amount_is_the_whole_requirement(self, position):
        assert not complaint(position)

    @pytest.mark.parametrize("position", [PenaltyPosition.NOT_APPLICABLE, PenaltyPosition.TO_BE_DETERMINED])
    def test_an_amount_beside_them_is_refused(self, position):
        """A number next to "not applicable" contradicts the sentence beside it,
        and one of the two is wrong on a document that goes out."""
        assert "contradicts" in complaint(position, Decimal("50000.00"), "A reason.")

    def test_and_the_refusal_names_the_position_as_the_auditor_sees_it(self):
        assert "Not applicable" in complaint(PenaltyPosition.NOT_APPLICABLE, Decimal("10.00"), "A reason.")

    def test_to_be_determined_is_a_real_answer_not_a_missing_one(self):
        """An auditor who has not settled the point needs somewhere to say so.
        Without it the only way to generate the report would be to assert one of
        the other two, which is worse than saying it is open."""
        assert not complaint(PenaltyPosition.TO_BE_DETERMINED)


class TestWhatIsNeverChecked:
    """The line this module does not cross.

    There is no schedule in this platform to check an amount against, and
    inventing a ceiling to validate one would be exactly the fabrication the
    figure is carefully not.
    """

    def test_a_very_large_amount_is_accepted(self):
        assert not complaint(PenaltyPosition.REFERRED, Decimal("999999999.99"), "A reason.")

    def test_a_very_small_one_is_too(self):
        assert not complaint(PenaltyPosition.REFERRED, Decimal("0.01"), "A reason.")

    def test_nothing_reads_the_reason_beyond_whether_there_is_one(self):
        """It is the auditor's characterisation. A platform that graded the
        wording would be substituting its judgement for theirs on the one field
        that exists to hold theirs."""
        assert not complaint(PenaltyPosition.REFERRED, Decimal("50000.00"), "x")

    def test_every_position_has_an_answer_one_way_or_the_other(self):
        """No position falls through to a silent pass. A position added later
        without a branch here would generate a report carrying whatever was
        typed beside it, unchecked."""
        for position in PenaltyPosition:
            with_amount = complaint(position, Decimal("100.00"), "A reason.")
            without = complaint(position)
            assert isinstance(with_amount, str) and isinstance(without, str)
            # Referred is the only one an amount is allowed under, and the only
            # one that is refused without one.
            assert bool(with_amount) is (position is not PenaltyPosition.REFERRED)
            assert bool(without) is (position is PenaltyPosition.REFERRED)


class TestOnlyAnImposedPenaltyIsStated:
    """The field asks what was *imposed*, and only a referral is that.

    Writing "not applicable" or "to be determined" into it states something the
    auditor did not: on an ordinary audit where no penalty question arose, the
    document would come back carrying a sentence about one. Those two leave the
    field exactly as it was before any of this existed - the auditor's to write,
    or to leave - while the position stays on the report row and the event log,
    so the audit trail keeps it and the document asserts nothing.
    """

    def test_a_referral_leads_with_the_position_and_the_amount(self):
        assert _penalty_text(
            {
                "imposed": True,
                "position_label": "Referred for penalty",
                "amount": "SAR 50,000.00",
                "reason": "Records not produced.",
            }
        ).startswith("Referred for penalty - SAR 50,000.00")

    def test_and_reproduces_the_reason_under_it(self):
        assert "Records not produced." in _penalty_text(
            {
                "imposed": True,
                "position_label": "Referred for penalty",
                "amount": "SAR 50,000.00",
                "reason": "Records not produced.",
            }
        )

    @pytest.mark.parametrize("label", ["Not applicable", "To be determined"])
    def test_a_position_that_imposes_nothing_states_nothing(self, label):
        assert _penalty_text({"imposed": False, "position_label": label, "amount": "", "reason": ""}) == ""

    def test_nothing_at_all_renders_nothing(self):
        assert _penalty_text({}) == ""

    def test_only_REFERRED_counts_as_imposed(self):
        """Read off the enum rather than off a label, because the labels are
        display text and a department may reword them."""
        from app.investigation.enums import PenaltyPosition

        imposing = {p for p in PenaltyPosition if p is PenaltyPosition.REFERRED}
        assert imposing == {PenaltyPosition.REFERRED}
        assert len(list(PenaltyPosition)) == 3


class TestWhichFieldItLandsIn:
    """The supplied template's own "Penalties imposed", not a field of ours.

    It went to "penalty consideration" first, which was wrong twice over. That
    label exists only in the fallback sections, so against the real document it
    reached nothing at all - the figure was stored, shown and logged, and the
    downloaded report said nothing about it. And in the fallback it sits under
    "Information requested and not provided", a heading whose own existence
    asserts a non-response, which most audits do not have.
    """

    def test_the_template_field_is_registered(self):
        from app.investigation.report import FIELD_SOURCES

        assert FIELD_SOURCES["penalties imposed"] == "report.penalty"

    def test_and_it_is_the_supplied_documents_own_field(self):
        """Not one this code invented. A department replacing the template
        keeps its penalty populated by naming the field the same way."""
        from app.investigation import docx_template
        from app.investigation.report import TEMPLATE_FILE

        _, sections = docx_template.parse(TEMPLATE_FILE.read_bytes())
        outcome = next(s for s in sections if s["key"] == "audit_outcome")
        assert any(f["label"] == "Penalties imposed" for f in outcome["fields"])

    def test_that_section_is_never_dropped(self):
        """Which is what makes the penalty reachable on every case. The one
        section that is dropped when empty is the non-response one, and a
        penalty is not evidence of a non-response."""
        from app.investigation import docx_template
        from app.investigation.report import TEMPLATE_FILE

        _, sections = docx_template.parse(TEMPLATE_FILE.read_bytes())
        outcome = next(s for s in sections if s["key"] == "audit_outcome")
        assert not outcome.get("omit_when_empty")

    def test_the_per_request_positions_keep_their_own_field(self):
        """Two different questions - one silence against the whole audit - and
        merging them would leave a reader unable to say which was which."""
        from app.investigation.report import FIELD_SOURCES

        assert FIELD_SOURCES["penalty consideration"] == "outcome.penalty_consideration"
