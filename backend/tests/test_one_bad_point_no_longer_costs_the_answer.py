"""A point that fails is dropped; the answer it was part of still arrives.

It used to be all or nothing. One refused figure withheld the whole reply, so an
answer with four sound findings and one percentage the model had worked out
itself read exactly the same as an answer that was wrong throughout - and on the
report that prompted this, two of the three refusals were the platform's own
fault and the auditor got nothing either way. What an auditor learns from that is
to stop asking.

A point is a claim that stands alone. That is what made it a point, and it is
what makes dropping one honest where dropping half a paragraph would not be.

Three things hold this together, and the tests below are in that order. The
retry still comes first, because a whole clean answer beats a salvaged one. What
is missing is declared, because four findings shown where there were five reads
as the complete picture. And the lead is not salvageable: it is the answer, and
one resting on a refused figure has nothing underneath it.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.ai.chat import _body, _check, _Checked, _withheld
from app.ai.context import (
    Basis,
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.ai.guards import GuardReport


def _context() -> CaseContext:
    """A case holding 43,210.00 and nothing else."""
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
                statement="Declared against reconstructed.",
                value=Decimal("43210.00"),
                unit=Unit.MONEY,
                basis=Basis.UNSTATED,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(),
    )


def _checked(payload: dict) -> _Checked:
    return _check(payload, _context(), allowed=[], shown="", retrieved="")


class TestTheGoodPointsSurvive:
    def test_a_point_with_an_invented_figure_is_dropped_alone(self) -> None:
        checked = _checked(
            {
                "answer": "The round is complete.",
                "points": [
                    "The sales reconciliation is short by 43,210.00.",
                    "Purchases rose 987,654.32 over the period.",
                    "Nothing has been requested from the taxpayer.",
                ],
            }
        )
        assert len(checked.dropped) == 1
        assert checked.kept == (
            "The sales reconciliation is short by 43,210.00.",
            "Nothing has been requested from the taxpayer.",
        )
        assert checked.salvageable

    def test_an_answer_whose_points_all_hold_is_clean(self) -> None:
        checked = _checked({"answer": "The round is complete.", "points": ["Nothing is outstanding."]})
        assert checked.clean
        assert checked.dropped == ()

    def test_a_lead_alone_is_still_an_answer_when_every_point_goes(self) -> None:
        """The lead is written to be read on its own, so it answers the question
        even where nothing survived beneath it."""
        checked = _checked(
            {"answer": "The round is complete.", "points": ["It came to 987,654.32.", "And 111,222.33."]}
        )
        assert checked.kept == ()
        assert len(checked.dropped) == 2
        assert checked.salvageable


class TestWhatIsMissingIsDeclared:
    def test_the_note_says_how_many_went(self) -> None:
        one = GuardReport(())
        checked = _checked({"answer": "Lead.", "points": ["It came to 987,654.32."]})
        note = _withheld(checked.dropped)
        assert note.startswith("One point is not shown here.")
        assert "987,654.32" in note, "The auditor cannot judge an omission they cannot see."
        assert one.clean  # the empty report is clean, guarding the fixture above

    def test_several_read_as_several(self) -> None:
        checked = _checked({"answer": "Lead.", "points": ["It was 987,654.32.", "And 111,222.33."]})
        assert _withheld(checked.dropped).startswith("2 points are not shown here.")

    def test_the_note_comes_after_what_it_qualifies(self) -> None:
        """A caveat read before the thing it qualifies is read twice."""
        body = _body("Lead.", ("a point",), "One point is not shown here.")
        assert body.index("a point") < body.index("One point is not shown")

    def test_the_note_carries_no_enum_names(self) -> None:
        """It is addressed to an auditor, not to the prompt."""
        checked = _checked({"answer": "Lead.", "points": ["It came to 987,654.32."]})
        assert "UNSOURCED_NUMBER" not in _withheld(checked.dropped)


class TestTheLeadIsNotSalvageable:
    def test_a_lead_that_fails_takes_the_answer_with_it(self) -> None:
        """It is the answer. Showing points beneath a sentence nobody may read
        would be worse than refusing, because the reader would supply their own."""
        checked = _checked({"answer": "The shortfall is 987,654.32.", "points": ["Nothing is outstanding."]})
        assert not checked.lead_report.clean
        assert not checked.salvageable

    def test_an_empty_lead_is_not_an_answer_either(self) -> None:
        checked = _checked({"answer": "   ", "points": ["Nothing is outstanding."]})
        assert not checked.salvageable


class TestTheRetryStillComesFirst:
    def test_every_complaint_reaches_the_correction(self) -> None:
        """A whole clean answer beats a salvaged one, so the second attempt is
        told about the points that would have been dropped as well as the lead."""
        checked = _checked({"answer": "The shortfall is 111,222.33.", "points": ["It came to 987,654.32."]})
        whole = checked.whole().summary()
        assert "111,222.33" in whole
        assert "987,654.32" in whole
