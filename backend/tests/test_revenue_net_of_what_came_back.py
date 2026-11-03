"""Revenue is compared net of what came back, and read from the classified chart.

A manufacturer's books carried 2,013,621.44 of revenue and 292,759.43 in a sales
returns account; net of it they came to the return's declared sales within three
halalas. Three comparisons read that chart three ways:

- the books against the sales register did not net the returns at all, and
  reported 283,384.39 of revenue the register was missing;
- the trial balance check against the return did not either, and put the
  returns account itself, 292,759.46 give or take, in front of an auditor as
  sales the return had not declared;
- the comparison against the return netted them - and the entry putting the
  same goods back into stock at cost with them, leaving 2,072.97 unexplained.

And the rulebook's own revenue rule found its accounts by searching their names
for "sales", which on that chart meant the output VAT on sales and the cost of
sales, and compared those with the register.

Goods that came back reach the books twice - at the price they were sold at,
against revenue, and at cost, back into stock. Only the first is revenue's to
net, every comparison of revenue now reads the same accounts for it, and the
rulebook's rule reads the chart an auditor classified.
"""

from __future__ import annotations

from decimal import Decimal

import app.rules.spec_rules  # noqa: F401 - registers the spec implementations
from app.domain.accounts import AccountRole
from app.investigation.enums import ExplanationCategory, RuleStatus
from app.rules import recon_bridges
from app.rules.engine import run
from app.rules.registry import execute, get_rule

from .spec_fixtures import account, case, declaration, row, vat_return

D = Decimal


def _books(*extra):
    return [
        account("4000", "Sales of goods", credit=D("1000000.00"), role=AccountRole.REVENUE_TRADING),
        account("4100", "Sales returns", debit=D("100000.00"), role=AccountRole.REVENUE_CONTRA),
        account(
            "5100", "Cost of goods returned", credit=D("2000.00"), role=AccountRole.SALES_RETURNS_INVENTORY
        ),
        # Both name "sales", and neither is revenue.
        account("2141", "VAT on sales", credit=D("135000.00"), role=AccountRole.VAT_OUTPUT),
        account("5000", "Cost of sales", debit=D("700000.00"), role=AccountRole.COST_OF_SALES),
        *extra,
    ]


def _sales(net: str = "900000.00"):
    value = D(net)
    return [
        row("INV-1", amount_excl_vat=value, vat_charged=value * D("0.15"), total_incl_vat=value * D("1.15"))
    ]


def _return(sales: str = "900000.00"):
    return vat_return(
        amounts={"standard_rated_sales": D(sales), "total_sales": D(sales)},
        vats={"standard_rated_sales": D(sales) * D("0.15")},
    )


def _returns_items(bridge):
    return [item for item in bridge.items if item.category is ExplanationCategory.CREDIT_NOTE]


class TestTheReconciliationCards:
    def test_the_books_against_the_register_net_the_returns(self):
        """The defect: 283,384.39 reported as revenue the register was missing."""
        bridge = recon_bridges.books_revenue(case(sales=_sales(), books=_books()))

        [item] = _returns_items(bridge)
        assert item.amount == D("100000.00")
        assert bridge.unexplained == D("0.00")

    def test_the_books_against_the_return_net_the_revenue_side_only(self):
        """The entry returning the goods to stock at cost is not revenue's."""
        bridge = recon_bridges.books_revenue_vs_return(case(returned=_return(), books=_books()))

        [item] = _returns_items(bridge)
        assert item.amount == D("100000.00")
        assert bridge.unexplained == D("0.00")

    def test_both_read_the_same_accounts(self):
        ctx = case(sales=_sales(), returned=_return(), books=_books())
        register = _returns_items(recon_bridges.books_revenue(ctx))
        declared = _returns_items(recon_bridges.books_revenue_vs_return(ctx))

        assert [i.amount for i in register] == [i.amount for i in declared]


class TestTheTrialBalanceCheck:
    @staticmethod
    def _outcome(ctx):
        return execute(ctx, [get_rule("EV-TB-001")])[0].outcome

    def test_declared_sales_are_compared_with_revenue_net_of_returns(self):
        """The defect: the returns account reported as undeclared sales."""
        outcome = self._outcome(case(returned=_return(), books=_books()))

        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["trial_balance_revenue"] == "900000.00"
        assert outcome.metrics["sales_returns_and_discounts"] == "100000.00"

    def test_a_real_difference_still_fires_and_says_what_it_netted(self):
        outcome = self._outcome(case(returned=_return("800000.00"), books=_books()))

        assert outcome.status is RuleStatus.EXCEPTION
        assert "net of sales returns and discounts" in outcome.summary


class TestTheRulebooksRevenueRule:
    @staticmethod
    def _outcome(ctx):
        return next(o for o in run(ctx, only=["REC-REV-001"]).outcomes)

    def test_it_reads_the_classified_chart_rather_than_the_names(self):
        """The defect: "VAT on sales" and "Cost of sales" read as revenue."""
        outcome = self._outcome(case(sales=_sales(), books=_books()))

        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["basis"].startswith("accounts classified as revenue")

    def test_exports_stand_beside_the_register_as_the_card_puts_them(self):
        export = declaration("EXP-1", customs_value=D("50000.00"), customs_duty=None, import_vat=None)
        outcome = self._outcome(case(sales=_sales("850000.00"), books=_books(), exports=[export]))

        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["exports"] == "50000.00"

    def test_a_real_difference_still_fires(self):
        outcome = self._outcome(case(sales=_sales("600000.00"), books=_books()))

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.failures[0].amount_sar == D("300000.00")

    def test_a_chart_nobody_classified_still_falls_back_to_the_names_and_says_so(self):
        books = [account("4000", "Sales revenue", credit=D("900000.00"))]
        outcome = self._outcome(case(sales=_sales(), books=books))

        assert outcome.status is RuleStatus.PASSED
        assert "no revenue account has been classified" in outcome.metrics["basis"]
