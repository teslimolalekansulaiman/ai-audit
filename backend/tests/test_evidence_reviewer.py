"""Reading the text a taxpayer's own records carry.

The register description is the only place on the file that says what the money
was for, and no arithmetic over the amount column reaches it. What makes it
safe to read with a model is not the prompt - it is that every reading is
quoted back and checked against what was actually sent.

What that check catches, and what it does not, is the whole of the design:

    caught       an item invented outright. No sentence in the source says it
    caught       a real sentence attached to a row that does not carry it
    not caught   a real sentence misread. The words are there; the meaning is
                 still the model's, and nothing downstream may treat it as fact
"""

import pytest

from app.ai.evidence import BEARINGS, Review, _accept
from app.ai.quoting import flatten, verify
from app.investigation.narrative import Gathering, Passage


def _passage(locator: str = "purchase-register#row-412", text: str = "") -> Passage:
    return Passage(
        locator=locator,
        text=text or "description: 60% دفعة مقدمة, Riyadh fit-out, contract 2024-118",
    )


def _entry(**kw) -> dict:
    return {
        "reading": kw.get("reading", "A staged contract payment, not a discount."),
        "quote": kw.get("quote", "60% دفعة مقدمة"),
        "locator": kw.get("locator", "purchase-register#row-412"),
        "bearing": kw.get("bearing", "AGAINST"),
    }


# --------------------------------------------------------------- the quote guard
class TestTheQuoteGuard:
    def test_a_reading_invented_outright_is_dropped_and_counted(self):
        review = _accept([_entry(quote="a supplier gift for the Eid party")], [_passage()])
        assert review.readings == ()
        assert review.unquoted == 1

    def test_a_quotation_that_is_in_the_passage_survives(self):
        review = _accept([_entry()], [_passage()])
        assert len(review.readings) == 1
        assert review.readings[0].bearing == "AGAINST"

    def test_a_quote_that_travelled_through_a_model_still_verifies(self):
        """Spaces move, punctuation is dropped, an Arabic presentation form comes
        back canonical. None of that makes it a different sentence."""
        review = _accept([_entry(quote="60%  دفعة   مقدمة,")], [_passage()])
        assert len(review.readings) == 1

    def test_content_that_differs_does_not_verify(self):
        """The one thing normalisation must never absorb."""
        assert not verify("70% دفعة مقدمة", _passage().text)
        assert verify("60% دفعة مقدمة", _passage().text)

    def test_a_quote_long_enough_to_be_the_whole_document_is_refused(self):
        """It would verify trivially against itself and prove nothing."""
        source = "x" * 900
        assert not verify(source, source)

    def test_an_empty_quote_never_verifies(self):
        assert not verify("", "anything at all")


class TestTheLocatorGuard:
    def test_a_reading_pointing_at_a_row_we_never_sent_is_dropped(self):
        """The expensive failure, and the easy one to leave out.

        A verified quote with a fabricated locator produces a reading that is
        genuinely in the file, attached to a row that does not say it - and an
        auditor who goes and looks finds real text there, so has no reason to
        doubt any of the rest.
        """
        review = _accept([_entry(locator="purchase-register#row-999")], [_passage()])
        assert review.readings == ()
        assert review.misplaced == 1

    def test_the_surviving_reading_carries_the_passage_it_came_from(self):
        review = _accept([_entry()], [_passage()])
        assert review.readings[0].passage is not None
        assert review.readings[0].passage.locator == "purchase-register#row-412"


class TestTheBearing:
    def test_an_invented_bearing_becomes_neutral_rather_than_dropping_the_reading(self):
        """The text it quoted is still real. Only the verdict on it is refused."""
        review = _accept([_entry(bearing="PROBABLY")], [_passage()])
        assert len(review.readings) == 1
        assert review.readings[0].bearing == "NEUTRAL"
        assert review.unclassified == 1

    @pytest.mark.parametrize("bearing", BEARINGS)
    def test_each_of_the_three_is_accepted(self, bearing):
        review = _accept([_entry(bearing=bearing)], [_passage()])
        assert review.readings[0].bearing == bearing

    def test_what_argues_against_is_reachable_on_its_own(self):
        """The set a challenge gets built from.

        An ordinary explanation written on the face of the register is the most
        useful thing the reviewer can find.
        """
        review = _accept(
            [_entry(bearing="AGAINST"), _entry(quote="contract 2024-118", bearing="NEUTRAL")],
            [_passage()],
        )
        assert len(review.against) == 1
        assert len(review.readings) == 2

    def test_neutral_is_a_real_answer_not_a_failure_to_answer(self):
        review = _accept([_entry(bearing="NEUTRAL")], [_passage()])
        assert review.read is True
        assert len(review.readings) == 1


class TestNonsense:
    def test_a_reading_with_no_statement_is_dropped(self):
        review = _accept([_entry(reading="")], [_passage()])
        assert review.readings == ()

    def test_something_that_is_not_an_object_is_dropped(self):
        review = _accept(["just a string", 42, None], [_passage()])
        assert review.readings == ()
        assert review.unquoted == 3

    def test_nothing_returned_is_a_complete_answer(self):
        review = _accept([], [_passage()])
        assert review.read is True
        assert review.readings == ()


class TestWhenNothingWasRead:
    def test_an_unread_review_says_why(self):
        review = Review.unread("No model is configured.")
        assert review.read is False
        assert review.readings == ()
        assert "No model is configured." in review.reason


# ------------------------------------------------------- what was not read
class TestSayingWhatWasNotRead:
    """Rule 1's other half: a closed selection must declare itself incomplete."""

    def test_a_truncated_read_says_how_much_it_missed(self):
        gathering = Gathering(coverage={"SALES_REGISTER": (60, 4200)})
        assert gathering.incomplete
        assert "60 of 4200" in gathering.limitation()

    def test_a_complete_read_claims_nothing(self):
        gathering = Gathering(coverage={"BANK_STATEMENT": (12, 12)})
        assert not gathering.incomplete
        assert gathering.limitation() == ""

    def test_the_limitation_names_every_short_dataset(self):
        gathering = Gathering(
            coverage={
                "SALES_REGISTER": (60, 4200),
                "PURCHASE_REGISTER": (60, 900),
                "BANK_STATEMENT": (5, 5),
            }
        )
        limitation = gathering.limitation()
        assert "sales register" in limitation
        assert "purchase register" in limitation
        assert "bank statement" not in limitation

    def test_the_limitation_reaches_the_prompt(self):
        """A cap the model is not told about is one it will read past."""
        gathering = Gathering(passages=(_passage(),), coverage={"SALES_REGISTER": (1, 4200)})
        assert gathering.as_prompt_dict()["limitation"]
        assert gathering.as_prompt_dict()["coverage"]["SALES_REGISTER"] == {
            "read": 1,
            "carrying_text": 4200,
        }


def test_flatten_folds_presentation_forms_and_spacing_but_not_words():
    assert flatten("ﻣﻘﺪﻣﺔ") == flatten("مقدمة")
    assert flatten("  60%,  advance ") == flatten("60% advance")
    assert flatten("60% advance") != flatten("70% advance")
