"""The trial balance, put in front of the investigation as a set of accounts.

Until this, the books reached the analytical enquiry as total debits, total
credits and a row count. Those three agree with each other on every trial
balance that balances, which is the point of a trial balance and the reason
they raise nothing: a set of books that adds up has told you it adds up.

Every question worth asking of a ledger is about a *part* of it. Revenue that
moved by more than the sales register accounts for. Work in progress that took
an addition no purchase explains. An output VAT control moving against the
return. A model shown two grand totals cannot ask any of them, not because it
was told not to but because it cannot see them.

So what is tested here is the seeing, and the two things that keep the seeing
honest: only what an auditor confirmed gets a heading, and what did not get one
is said rather than dropped.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation import enquiry

from .spec_fixtures import account, case, ledger, row, vat_return

D = Decimal


def books(*accounts):
    """A case whose trial balance is what the test is about.

    A sales register goes in beside it because the enquiry refuses to run on
    one document - there is no relationship between two things when there is
    only one thing - and every question this layer exists to reach is about
    the books against something else.
    """
    return case(
        sales=[row(amount_excl_vat=D("800000.00"), vat_charged=D("120000.00"))],
        books=ledger(list(accounts)),
        returned=vat_return(amounts={"total_sales": D("800000.00")}),
    )


def revenue(**kwargs):
    return account("4000", "Sales revenue", role=AccountRole.REVENUE_TRADING, **kwargs)


def labels(found) -> list[str]:
    return [figure.label for figure in found.figures]


class TestTheBooksArriveAsAccountsNotTotals:
    """The whole point of the change: a question can now be about revenue
    rather than about a trial balance."""

    def test_the_grand_totals_are_still_there(self):
        """They are the file's own control and a fact about it. Nothing here
        replaces them; the per-account figures sit beside them."""
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert "trial balance, total debits" in labels(found)
        assert "trial balance, total credits" in labels(found)

    def test_a_confirmed_role_gets_its_own_figures(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert any("trading revenue in the books" in label for label in labels(found))

    def test_the_movement_is_stated_not_only_the_balance(self):
        """What was posted in the period is the figure a question is usually
        about, and it is not recoverable from two balances."""
        found = enquiry.picture(books(revenue(opening_credit=D("0.00"), period_credit=D("900000.00"))))
        assert any("credits posted in the period" in label for label in labels(found))

    def test_debits_and_credits_in_the_period_stay_apart(self):
        """A receivable billed a million and collected a million moved by
        nothing. Netting the two columns would report exactly that, and the
        question about the billing would never be asked."""
        found = enquiry.picture(
            books(
                account(
                    "1200",
                    "Trade receivables",
                    role=AccountRole.RECEIVABLES,
                    period_debit=D("1000000.00"),
                    period_credit=D("1000000.00"),
                )
            )
        )
        assert any("debits posted in the period" in label for label in labels(found))
        assert any("credits posted in the period" in label for label in labels(found))

    def test_each_tier_the_file_states_arrives(self):
        found = enquiry.picture(
            books(
                account(
                    "1500",
                    "Capital work in progress",
                    role=AccountRole.WORK_IN_PROGRESS,
                    opening_debit=D("100000.00"),
                    period_debit=D("640000.00"),
                    closing_debit=D("740000.00"),
                )
            )
        )
        found_labels = labels(found)
        for tier in ("opening balance", "debits posted in the period", "closing balance"):
            assert any(f"capital work in progress in the books, {tier}" == label for label in found_labels)

    def test_a_tier_the_file_does_not_state_is_absent_rather_than_zero(self):
        """A file carrying balances and no movement columns states two tiers,
        and a movement of 0.00 invented for the other two would read as an
        account nothing was posted to all period."""
        found = enquiry.picture(
            books(
                revenue(
                    opening_credit=D("100000.00"),
                    period_debit=None,
                    period_credit=None,
                    closing_credit=D("900000.00"),
                )
            )
        )
        assert not any("posted in the period" in label for label in labels(found))

    def test_a_role_with_nothing_in_it_is_not_a_line(self):
        """Forty headings of zero are forty lines the real figures hide
        among."""
        found = enquiry.picture(
            books(
                revenue(period_credit=D("900000.00")),
                account("1900", "Suspense", role=AccountRole.CLEARING_SUSPENSE, period_debit=D("0.00")),
            )
        )
        assert not any("clearing" in label.lower() for label in labels(found))

    def test_a_role_not_on_this_file_is_not_a_line(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert not any("intercompany" in label.lower() for label in labels(found))


class TestOnlyWhatAnAuditorConfirmed:
    """The confirm gate is the reason the account taxonomy exists. Reasoning
    about a role nobody signed would walk around it in the one place where the
    reasoning is least checkable."""

    def test_an_unconfirmed_account_gets_no_heading(self):
        found = enquiry.picture(books(account("4000", "Sales revenue", period_credit=D("900000.00"))))
        assert not any("in the books" in label for label in labels(found))

    def test_and_its_figures_are_still_inside_the_totals(self):
        """Suppressing the heading is not suppressing the file. The control
        the trial balance states about itself is a fact about the file, and it
        needs no classification to be true."""
        found = enquiry.picture(books(account("4000", "Sales revenue", period_credit=D("900000.00"))))
        assert any(figure.label == "trial balance, total credits" for figure in found.figures)

    def test_nothing_confirmed_says_so(self):
        found = enquiry.picture(books(account("4000", "Sales revenue", period_credit=D("900000.00"))))
        assert any("has been classified yet" in note for note in found.notes)

    def test_a_part_confirmed_file_reports_what_it_could_not_place(self):
        """Working rule 1: a classification kept as a fast path reports how
        much of the population it could not classify. An incompleteness that
        is visible is a limitation; a silent one is a false pass."""
        found = enquiry.picture(
            books(
                revenue(period_credit=D("900000.00")),
                account("9999", "Something", period_debit=D("5000.00")),
            )
        )
        assert any("1 of 2 trial balance account is not classified yet" in note for note in found.notes)

    def test_and_the_note_reads_as_english_when_several_are_unplaced(self):
        found = enquiry.picture(
            books(
                revenue(period_credit=D("900000.00")),
                account("9998", "Something", period_debit=D("5000.00")),
                account("9999", "Something else", period_debit=D("6000.00")),
            )
        )
        assert any("2 of 3 trial balance accounts are not classified yet" in note for note in found.notes)

    def test_a_fully_confirmed_file_reports_no_gap(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert not any("not classified yet" in note for note in found.notes)

    def test_not_classified_is_an_answer_and_keeps_its_heading(self):
        """An auditor who looked and could not say has answered. That is a
        different state from nobody having looked, and it is the one state
        where a figure under "not classified" is the honest place for it."""
        found = enquiry.picture(
            books(account("9999", "Something", role=AccountRole.UNCLASSIFIED, period_debit=D("5000.00")))
        )
        assert any("not classified in the books" in label for label in labels(found))


class TestTheFiguresSayHowToReadThem:
    """A page of signed figures with no stated convention is a page on which
    half the questions are backwards."""

    def test_the_sign_convention_is_stated_once(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert any("debits-positive" in note for note in found.notes)

    def test_and_only_where_there_is_something_to_apply_it_to(self):
        found = enquiry.picture(books(account("4000", "Sales revenue", period_credit=D("900000.00"))))
        assert not any("debits-positive" in note for note in found.notes)

    def test_a_credit_balance_arrives_negative(self):
        found = enquiry.picture(books(revenue(closing_credit=D("900000.00"), period_credit=None)))
        closing = [f for f in found.figures if f.label.endswith("closing balance")]
        assert closing and closing[0].value < 0

    def test_a_debit_balance_arrives_positive(self):
        found = enquiry.picture(
            books(
                account(
                    "1500",
                    "Capital work in progress",
                    role=AccountRole.WORK_IN_PROGRESS,
                    closing_debit=D("740000.00"),
                    period_debit=None,
                )
            )
        )
        closing = [f for f in found.figures if f.label.endswith("closing balance")]
        assert closing and closing[0].value > 0

    def test_the_notes_reach_the_model(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert "debits-positive" in found.render()

    def test_a_case_with_no_books_states_no_note_about_them(self):
        found = enquiry.picture(case(sales=[row()], returned=vat_return()))
        assert not found.notes


class TestTheBooksAreStillOneSource:
    """Every trial balance figure says it came from the trial balance. The
    refusal to run on one document counts sources, and per-account labels that
    each claimed their own source would turn one document into fifteen."""

    def test_every_account_figure_names_the_trial_balance(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert {f.source for f in found.figures if "in the books" in f.label} == {"trial balance"}

    def test_books_alone_are_not_a_relationship(self):
        found = enquiry.picture(case(books=ledger([revenue(period_credit=D("900000.00"))])))
        assert not found.usable


class TestTheReturnArrivesWholeAndByItsOwnNames:
    """Three boxes picked by hand are three comparisons somebody thought of in
    advance. One of the three was keyed to a column name rather than a box, so
    it resolved to nothing on every case ever run."""

    def test_a_box_is_named_the_way_the_form_names_it(self):
        found = enquiry.picture(
            books(revenue(period_credit=D("900000.00"))),
        )
        assert any("box 6 Total sales" in label for label in labels(found))

    def test_the_box_that_used_to_resolve_to_nothing_now_arrives(self):
        found = enquiry.picture(
            case(
                sales=[row()],
                books=ledger([revenue(period_credit=D("900000.00"))]),
                returned=vat_return(amounts={"zero_rated_domestic_sales": D("400000.00")}),
            )
        )
        assert any("Zero rated domestic sales" in label for label in labels(found))

    def test_the_vat_on_a_box_arrives_beside_its_value(self):
        """An output VAT control in the books has nothing to be asked against
        unless the tax the return declares is on the same page."""
        found = enquiry.picture(
            case(
                sales=[row()],
                books=ledger([revenue(period_credit=D("900000.00"))]),
                returned=vat_return(
                    amounts={"standard_rated_sales": D("800000.00")},
                    vats={"standard_rated_sales": D("120000.00")},
                ),
            )
        )
        assert any("the VAT on it" in label for label in labels(found))

    def test_a_box_the_return_does_not_state_is_absent(self):
        found = enquiry.picture(books(revenue(period_credit=D("900000.00"))))
        assert not any("Exempt purchases" in label for label in labels(found))


class TestThePeriodComesFromTheCase:
    """Working rule 2: facts about the file come from the case, not from a
    document that may be absent. And a movement judged without its period is a
    rate judged with the denominator withheld."""

    def test_the_case_states_its_period(self):
        assert enquiry.period_of(books(revenue(period_credit=D("900000.00")))) == "2025-01-01 to 2025-03-31"

    def test_a_case_with_no_period_says_nothing_rather_than_guessing(self):
        ctx = books(revenue(period_credit=D("900000.00")))
        ctx.period_from, ctx.period_to = None, None
        assert enquiry.period_of(ctx) == ""

    def test_one_end_of_the_period_is_better_than_neither(self):
        ctx = books(revenue(period_credit=D("900000.00")))
        ctx.period_from = None
        assert enquiry.period_of(ctx) == "the period ending 2025-03-31"
