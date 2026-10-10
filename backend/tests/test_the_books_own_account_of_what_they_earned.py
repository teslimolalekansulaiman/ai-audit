"""Revenue, advances and other income against the return rather than the register.

The books were already put against the sales register, and the audit rule asks
something else: put them against the return. The two are not the same question.
A register can be complete against the books and still not be what was filed,
and plenty of returns are prepared from something other than the register - so
the side of the triangle that was missing is the one this draws.

Three populations on the books' side, and each is there because leaving it out
understates what the return should have carried.

Revenue is the obvious one.

Money taken before the supply is not. Its tax point can fall on the payment, so
the return declares it, while the accounts hold it as a liability until the
supply happens. A books side without it reads low against a return that
included it - which looks like the return over-declaring, and is the taxpayer
doing it correctly.

Income the books call other is the third, because a label is not a VAT
treatment. It is put on the screen beside the difference rather than left out
on a guess about what is in it.

And what nobody confirmed is named. A case where no advances account was
classified and a case where the taxpayer takes no advances produce the same
figure, and only the first is a reason to look again - which is working rule 1:
an incompleteness that is visible is a limitation, one that is silent is a
false pass.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal


def _books_vs_return(books, *, sales="1000.00"):
    results = run(case(returned=vat_return(amounts={"standard_rated_sales": D(sales)}), books=books))
    return next(r for r in results if r.kind is ReconciliationKind.BOOKS_REVENUE_VS_RETURN)


#: 900 earned, 100 taken before the supply. The return declares 1,000 because
#: the tax point on the advance fell on the payment.
EARNED_AND_TAKEN = [
    account("4000", "Sales revenue", credit=D("900.00"), role=AccountRole.REVENUE_TRADING),
    account("2300", "Customer advances", credit=D("100.00"), role=AccountRole.ADVANCES_RECEIVED),
]


class TestTheComparisonExists:
    def test_the_books_are_put_against_the_return(self):
        found = _books_vs_return(ledger(EARNED_AND_TAKEN))
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.reconstructed == D("1000.00")
        assert "VAT return" in found.bridge.reconstructed_source

    def test_it_is_not_the_comparison_against_the_register(self):
        """Two comparisons of the books' revenue, against two documents. The
        one that already existed asks whether the register carries what the
        books recorded; this asks whether the return does."""
        both = {r.kind for r in run(case(returned=vat_return(), books=ledger(EARNED_AND_TAKEN), sales=[]))}
        assert ReconciliationKind.BOOKS_REVENUE_VS_RETURN in both
        assert ReconciliationKind.BOOKS_REVENUE in both


class TestTheThreePopulations:
    def test_money_taken_before_the_supply_is_on_the_books_side(self):
        """The defect this exists to prevent. Revenue alone is 900 against a
        return of 1,000, which reads as the taxpayer declaring 100 they never
        earned - and what they did was declare an advance on the day they were
        paid for it, which is right."""
        found = _books_vs_return(ledger(EARNED_AND_TAKEN))
        assert found.bridge.declared == D("1000.00"), "900 earned plus 100 taken"
        assert found.bridge.unexplained == D("0.00")

    def test_revenue_alone_would_have_reported_a_difference(self):
        found = _books_vs_return(ledger(EARNED_AND_TAKEN[:1]))
        assert found.bridge.declared == D("900.00")
        assert found.bridge.unexplained != D("0.00")

    def test_other_income_is_counted_rather_than_guessed_about(self):
        """Not automatically a taxable supply, and not automatically outside
        the tax either. The account label decides neither, so the figure goes
        on the screen next to the difference."""
        books = ledger(
            [
                account("4000", "Sales revenue", credit=D("900.00"), role=AccountRole.REVENUE_TRADING),
                account("4900", "Sundry income", credit=D("100.00"), role=AccountRole.REVENUE_OTHER),
            ]
        )
        found = _books_vs_return(books)
        assert found.bridge.declared == D("1000.00")
        assert "1 of them confirmed as other income" in found.bridge.declared_source

    def test_an_advance_released_into_revenue_moves_the_figure_back(self):
        """The net movement, not the credits. An advance taken last period and
        earned in this one is revenue now and was declared then; counting the
        credit alone would count it twice."""
        books = ledger(
            [
                account("4000", "Sales revenue", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING),
                account("2300", "Customer advances", debit=D("250.00"), role=AccountRole.ADVANCES_RECEIVED),
            ]
        )
        assert _books_vs_return(books, sales="750.00").bridge.declared == D("750.00")


class TestWhatTheFileCouldNotSupply:
    def test_an_unconfirmed_advances_account_is_named_and_not_assumed_nil(self):
        books = ledger(
            [account("4000", "Sales revenue", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING)]
        )
        assert "no advance account confirmed" in _books_vs_return(books).bridge.declared_source

    def test_the_counts_are_stated_where_they_are_there(self):
        found = _books_vs_return(ledger(EARNED_AND_TAKEN))
        assert "1 revenue account(s)" in found.bridge.declared_source
        assert "1 advance account(s)" in found.bridge.declared_source

    def test_it_says_which_columns_the_books_figure_came_from(self):
        found = _books_vs_return(ledger(EARNED_AND_TAKEN))
        assert "the period's movement, as the trial balance states it" in found.bridge.declared_source

    def test_a_case_with_no_return_does_not_run(self):
        results = run(case(books=ledger(EARNED_AND_TAKEN)))
        found = next(r for r in results if r.kind is ReconciliationKind.BOOKS_REVENUE_VS_RETURN)
        assert found.status is ReconciliationStatus.NOT_RUN

    def test_and_neither_does_a_case_whose_accounts_nobody_settled(self):
        """Working rule 2's gate, and the decline names its cause rather than
        reporting a comparison that looked at nothing. An account whose role a
        model proposed and nobody confirmed is not one a reconciliation may use.

        The floor, and only the floor. A chart where some of what this reads has
        been confirmed runs on that and reports the rest as value nobody placed -
        see ``test_a_comparison_waits_on_what_it_reads``. This is the case below
        it, where there is no population at all.
        """
        books = ledger([account("4000", "Sales revenue", credit=D("1000.00"), role=None)])
        found = _books_vs_return(books)
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert "nothing to put against the other side" in found.blocked.says
        assert "Its one account is still to be settled: 4000 Sales revenue" in found.blocked.says


class TestSalesReturns:
    def test_they_are_named_rather_than_folded_into_the_figure(self):
        """The books carry revenue gross of what came back and the return's
        boxes are net of it. A sales return is a thing that happened, so it is
        a line an auditor can read rather than an adjustment to arithmetic."""
        books = ledger(
            [
                account("4000", "Sales revenue", credit=D("1100.00"), role=AccountRole.REVENUE_TRADING),
                account("4100", "Sales returns", debit=D("100.00"), role=AccountRole.REVENUE_CONTRA),
            ]
        )
        found = _books_vs_return(books)
        labels = [item.label for item in found.bridge.items]
        assert any("Sales returns and discounts" in label for label in labels)
