"""Lines from another period are one cause, not three.

A construction company's purchase register for June carried April's and May's
invoices as well. The June return declared June's, which is right, and the
platform reported the register's surplus three ways: the purchase comparison
left 1,026,086.22 unexplained, the input tax comparison 153,913.04, the period
check found the two lines dated outside June, and the books comparison read the
same value as stock nobody bought. One cause, three issues, and the first of
them wrong about what it had found - nothing about those lines was unexplained.

So lines dated outside the period are named as a reconciling item inside each
comparison of a register against something that covers only the period - and
only where the figures say the other side leaves them out: the item has to
narrow the difference and must not carry it past zero by more than the
tolerance. A return that included them reconciles without it, and adding it
there would manufacture a difference of exactly their value. Whether the lines
belong to an earlier return, a later one or none is the period check's question,
and it stays the one issue.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import ExplanationCategory, ReconciliationKind, ReconciliationStatus, RuleStatus
from app.rules import recon_bridges, recon_runner  # noqa: F401 - registers the builders
from app.rules.reconciliation import input_vat_bridge, output_vat_bridge, purchase_bridge, sales_bridge
from app.rules.registry import all_rules, execute

from .spec_fixtures import account, case, credit_note, row, vat_return

D = Decimal


def _line(number: str, when: date, net: str, vat: str):
    return row(
        number,
        invoice_date=when,
        amount_excl_vat=D(net),
        vat_charged=D(vat),
        total_incl_vat=D(net) + D(vat),
    )


#: One line inside the period (Q1 2025) and two dated before it.
INSIDE = _line("P-3", date(2025, 3, 10), "100000.00", "15000.00")
EARLY = [
    _line("P-1", date(2024, 11, 10), "40000.00", "6000.00"),
    _line("P-2", date(2024, 12, 10), "20000.00", "3000.00"),
]


def _purchases_return(net: str, vat: str):
    return vat_return(
        amounts={"standard_rated_purchases": D(net), "total_purchases": D(net)},
        vats={"standard_rated_purchases": D(vat)},
    )


def _timing(bridge):
    return [item for item in bridge.items if item.category is ExplanationCategory.TIMING]


class TestTheReturnLeavesThemOut:
    def setup_method(self):
        self.ctx = case(purchases=[INSIDE, *EARLY], returned=_purchases_return("100000.00", "15000.00"))

    def test_the_purchase_difference_is_named_as_those_lines(self):
        bridge = purchase_bridge(self.ctx)
        assert bridge.raw_difference == D("-60000.00")
        [item] = _timing(bridge)
        assert item.amount == D("-60000.00")
        assert "2 line(s) dated outside the period under audit (2 dated before 2025-01-01)" in item.label
        assert "appears not to include" in item.label
        assert bridge.unexplained == D("0.00")

    def test_so_is_the_input_tax_on_them(self):
        bridge = input_vat_bridge(self.ctx)
        [item] = _timing(bridge)
        assert item.amount == D("-9000.00")
        assert bridge.unexplained == D("0.00")

    def test_the_comparisons_are_explained_rather_than_unexplained(self):
        found = {r.spec.kind: r.status for r in recon_runner.run(self.ctx)}
        assert found[ReconciliationKind.PURCHASE] is ReconciliationStatus.EXPLAINED
        assert found[ReconciliationKind.INPUT_VAT] is ReconciliationStatus.EXPLAINED

    def test_the_rules_pass_and_say_what_it_took(self):
        wanted = [r for r in all_rules() if r.spec.code in ("RC-PUR-001", "RC-PUR-002")]
        for executed in execute(self.ctx, rules=wanted):
            assert executed.outcome.status is RuleStatus.PASSED, executed.outcome.summary
            assert "once the reconciling items are taken out" in executed.outcome.summary

    def test_the_period_check_is_still_the_issue(self):
        """The cause is not explained away - only its double counting is."""
        [period] = execute(self.ctx, rules=[r for r in all_rules() if r.spec.code == "PR-PER-001"])
        assert period.outcome.status is RuleStatus.WARNING
        assert period.outcome.records_affected == 2


class TestTheReturnIncludesThem:
    def test_a_return_that_carried_them_gets_no_item(self):
        ctx = case(purchases=[INSIDE, *EARLY], returned=_purchases_return("160000.00", "24000.00"))
        bridge = purchase_bridge(ctx)
        assert _timing(bridge) == []
        assert bridge.unexplained == D("0.00")

    def test_a_return_that_carried_some_of_them_is_not_explained_by_all_of_them(self):
        """Taking the whole 60,000 off a 20,000 difference would report 40,000 the
        other way - a difference the item manufactured. The item does not overshoot."""
        ctx = case(purchases=[INSIDE, *EARLY], returned=_purchases_return("140000.00", "21000.00"))
        bridge = purchase_bridge(ctx)
        assert _timing(bridge) == []
        assert bridge.unexplained == D("-20000.00")

    def test_a_difference_the_other_way_is_not_touched(self):
        """Lines outside the period cannot explain a return declaring more."""
        ctx = case(purchases=[INSIDE, *EARLY], returned=_purchases_return("200000.00", "30000.00"))
        assert _timing(purchase_bridge(ctx)) == []


class TestEitherSideOfThePeriod:
    def test_a_later_line_is_counted_as_later(self):
        late = _line("P-9", date(2025, 4, 2), "5000.00", "750.00")
        ctx = case(purchases=[INSIDE, late], returned=_purchases_return("100000.00", "15000.00"))
        [item] = _timing(purchase_bridge(ctx))
        assert "(1 dated after 2025-03-31)" in item.label

    def test_a_credit_note_outside_the_period_reduces_the_item(self):
        note = credit_note(
            "CN-1",
            against="P-1",
            invoice_date=date(2024, 12, 20),
            amount_excl_vat=D("-10000.00"),
            vat_charged=D("-1500.00"),
            total_incl_vat=D("-11500.00"),
        )
        ctx = case(purchases=[INSIDE, *EARLY, note], returned=_purchases_return("100000.00", "15000.00"))
        [item] = _timing(purchase_bridge(ctx))
        assert item.amount == D("-50000.00")

    def test_a_case_with_no_period_names_nothing(self):
        ctx = case(
            purchases=[INSIDE, *EARLY],
            returned=_purchases_return("100000.00", "15000.00"),
            period=(None, None),
        )
        assert _timing(purchase_bridge(ctx)) == []


class TestTheSalesSide:
    def test_sales_dated_outside_the_period_are_named_the_same_way(self):
        early = _line("S-1", date(2024, 12, 28), "30000.00", "4500.00")
        inside = _line("S-2", date(2025, 2, 1), "70000.00", "10500.00")
        returned = vat_return(
            amounts={"standard_rated_sales": D("70000.00"), "total_sales": D("70000.00")},
            vats={"standard_rated_sales": D("10500.00")},
        )
        ctx = case(sales=[early, inside], returned=returned)
        for bridge, amount in ((sales_bridge(ctx), "-30000.00"), (output_vat_bridge(ctx), "-4500.00")):
            [item] = _timing(bridge)
            assert item.amount == D(amount)
            assert bridge.unexplained == D("0.00")


class TestTheBooks:
    def test_cost_of_sales_for_the_period_is_not_read_as_stock_nobody_bought(self):
        books = [account("5000", "Cost of sales", debit=D("100000.00"), role=AccountRole.COST_OF_SALES)]
        ctx = case(purchases=[INSIDE, *EARLY], books=books)
        bridge = recon_bridges.books_inventory(ctx)
        [item] = [i for i in _timing(bridge) if "dated outside" in i.label]
        assert item.amount == D("-60000.00")
        assert "the books' movement for the period appears not to include" in item.label
        assert bridge.unexplained == D("0.00")
