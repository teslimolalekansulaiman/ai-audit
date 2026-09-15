"""Questions the figures raise that nothing predefined asks.

Every other origin needs somebody to have written the question down first. This
one is the investigation looking at what the documents add up to, which is the
first thing an auditor does with a file and the last thing the platform could.

What is tested is almost entirely the restraint. A model handed a page of
totals and asked to reason will restate them, rank them, and conclude from
them, and each of those reads on a screen exactly like something that was
measured. So the figures go in, questions come out, and every number in the
reply is removed on the way.
"""

from decimal import Decimal

from app.investigation import enquiry
from app.investigation.enums import SignalOrigin

from .spec_fixtures import (
    account,
    bank,
    bank_line,
    case,
    declaration,
    import_register,
    ledger,
    row,
    vat_return,
)

D = Decimal


def reply(*questions) -> str:
    import json

    return json.dumps({"questions": list(questions)})


def question(text="Why are purchases so far above sales?", **kwargs) -> dict:
    return {"question": text, "why": "It is either stock or undeclared sales.", **kwargs}


def busy_case():
    """Purchases well above sales. Breaks no rule and reconciles to the riyal."""
    return case(
        sales=[
            row(number=f"S-{i}", amount_excl_vat=D("100000.00"), vat_charged=D("15000.00")) for i in range(3)
        ],
        purchases=[
            row(number=f"P-{i}", amount_excl_vat=D("140000.00"), vat_charged=D("21000.00")) for i in range(3)
        ],
        returned=vat_return(amounts={"total_sales": D("300000.00")}),
    )


class TestThePictureIsCounted:
    """Everything shown to the model is arithmetic over parsed rows. That is
    what makes it safe to hand over and reason about."""

    def test_it_states_each_document_it_holds(self):
        found = enquiry.picture(busy_case())
        sources = {figure.source for figure in found.figures}
        assert {"sales register", "purchase register", "VAT return"} <= sources

    def test_it_counts_the_rows_behind_each_total(self):
        found = enquiry.picture(busy_case())
        assert any(count.rows == 3 for count in found.counts)

    def test_it_reads_a_bank_statement(self):
        found = enquiry.picture(case(statement=bank([bank_line(deposit_amount=D("5000"))])))
        assert any("money in" in figure.label for figure in found.figures)

    def test_it_reads_a_trial_balance(self):
        found = enquiry.picture(case(books=ledger([account(credit=D("100.00"))])))
        assert any("trial balance" in figure.label for figure in found.figures)

    def test_it_reads_customs_declarations(self):
        found = enquiry.picture(case(declarations=import_register([declaration()])))
        assert any("import declarations" in figure.label for figure in found.figures)

    def test_one_document_is_not_a_relationship(self):
        """The refusal that stops this inventing something out of one number.
        A single total has nothing to be asked about."""
        found = enquiry.picture(case(sales=[row()]))
        assert not found.usable

    def test_two_documents_are(self):
        assert enquiry.picture(busy_case()).usable

    def test_what_was_already_raised_is_shown_so_it_is_not_asked_twice(self):
        found = enquiry.picture(busy_case(), already_asked=("The register does not reconcile.",))
        assert "does not reconcile" in found.render()


class TestNothingNumericSurvives:
    """The guard that earns this layer. A restated total on a screen beside
    measured signals reads as measured, and the model was shown every total."""

    def test_a_figure_in_a_question_is_removed(self):
        got = enquiry.accept(reply(question("Purchases of 420,000.00 exceed sales of 300,000.00 - why?")))
        assert "420,000" not in got.questions[0].question
        assert "a stated amount" in got.questions[0].question

    def test_a_figure_in_the_reasoning_is_removed_too(self):
        got = enquiry.accept(reply({"question": "Why?", "why": "The gap is 120,000.00."}))
        assert "120,000" not in got.questions[0].why

    def test_a_signal_from_here_carries_no_amount_at_all(self):
        """Not a zero and not the figure it was shown. The amount arrives when
        a probe measures one."""
        signals = enquiry.to_signals(enquiry.accept(reply(question())))
        assert signals[0].amount is None

    def test_a_signal_from_here_is_never_counted_as_measured(self):
        signals = enquiry.to_signals(enquiry.accept(reply(question())))
        assert signals[0].origin is SignalOrigin.ANALYTICAL_ENQUIRY
        assert not signals[0].measured


class TestWhatItRefuses:
    def test_a_reply_that_is_not_the_shape_asked_for_declines(self):
        got = enquiry.accept("not json at all")
        assert not got.questions
        assert got.declined

    def test_an_entry_with_no_question_is_discarded(self):
        got = enquiry.accept(reply({"why": "something"}, question()))
        assert len(got.questions) == 1
        assert got.discarded == 1

    def test_the_same_question_twice_is_kept_once(self):
        got = enquiry.accept(reply(question(), question()))
        assert len(got.questions) == 1

    def test_a_question_about_something_already_raised_is_dropped(self):
        """Otherwise a bridge's difference arrives a second time under a vaguer
        name, and the auditor has to work out they are the same thing."""
        text = "Why are purchases so far above sales?"
        got = enquiry.accept(reply(question(text)), already_asked=(text,))
        assert not got.questions
        assert got.discarded == 1

    def test_it_stops_at_the_cap(self):
        """A model given room will fill it.

        The questions are worded without digits on purpose: numbered ones are
        stripped to the same sentence by the figure guard and then collapsed by
        the deduplicator, which would pass this test for the wrong reason.
        """
        subjects = ["sales", "purchases", "the bank", "the books", "imports", "exports"]
        many = [question(f"Why does {subject} sit where it does?") for subject in subjects]
        got = enquiry.accept(reply(*many))
        assert len(got.questions) == enquiry.MAX_QUESTIONS

    def test_no_questions_is_a_real_answer_and_says_so(self):
        got = enquiry.accept(reply())
        assert not got.questions
        assert got.declined


class TestTheSameQuestionNextRound:
    def test_a_key_is_derived_from_the_words_not_a_counter(self):
        """So round two lands on round one's hypothesis and keeps what was
        established, instead of presenting one question as two."""
        first = enquiry.accept(reply(question())).questions[0]
        again = enquiry.accept(reply(question())).questions[0]
        assert first.key == again.key

    def test_wording_that_differs_only_in_punctuation_is_the_same_question(self):
        one = enquiry.accept(reply(question("Why are purchases above sales?"))).questions[0]
        two = enquiry.accept(reply(question("Why are purchases above sales??"))).questions[0]
        assert one.key == two.key

    def test_a_different_question_gets_a_different_key(self):
        one = enquiry.accept(reply(question("Why are purchases above sales?"))).questions[0]
        two = enquiry.accept(reply(question("Why is the bank so far from revenue?"))).questions[0]
        assert one.key != two.key


class TestWhatReachesTheInvestigation:
    def test_the_question_is_the_statement_an_auditor_reads(self):
        signals = enquiry.to_signals(enquiry.accept(reply(question())))
        assert signals[0].statement == "Why are purchases so far above sales?"

    def test_it_says_it_had_no_rule_behind_it(self):
        signals = enquiry.to_signals(enquiry.accept(reply(question())))
        assert "no rule or bridge" in signals[0].detail["raised_by"]

    def test_it_carries_what_the_model_would_look_at(self):
        signals = enquiry.to_signals(
            enquiry.accept(reply(question(would_look_at=["purchase register", "trial balance"])))
        )
        assert "trial balance" in signals[0].detail["would_look_at"]
