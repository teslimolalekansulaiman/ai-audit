"""A return that leaves another period's lines out is not charged with their tax.

A construction company's June register carried April's and May's invoices as
well; the June return declared June's. The reconciliation already named those
lines as the reason the register and the return differed, and still the case
reported their tax four more times: the period check priced 153,913.04 of VAT
into the issue it raised, the card measuring tax claimed late reported all of it
as unexplained, and two rulebook rules comparing the return with the register
each raised it as a Critical - so the sign-off total counted it twice more.

One test now answers all of them, the one the reconciliation runs: the return
disagrees with the whole register and agrees with it less the lines dated
outside the period. Where it does, no tax on those lines moves in this period.
The lines stay the period check's issue, because which return they belong to is
still nobody's answer - only the tax this return was charged with is withdrawn.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import app.rules.spec_rules  # noqa: F401 - registers the spec implementations
from app.investigation.enums import ReconciliationStatus, RuleStatus
from app.rules import recon_bridges, recon_runner  # noqa: F401 - registers the builders
from app.rules.engine import run
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, row, vat_return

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


def _purchases(vat: str):
    net = D(vat) / D("0.15")
    return case(
        purchases=[INSIDE, *EARLY],
        returned=vat_return(
            amounts={"standard_rated_purchases": net, "total_purchases": net},
            vats={"standard_rated_purchases": D(vat)},
        ),
    )


def _period_check(ctx, code="PR-PER-001"):
    [executed] = execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])
    return executed.outcome


def _spec(ctx, rule_id):
    return next(o for o in run(ctx, only=[rule_id]).outcomes)


class TestTheReturnLeavesThemOut:
    def setup_method(self):
        self.ctx = _purchases("15000.00")

    def test_the_period_check_is_still_the_issue_and_prices_no_tax(self):
        outcome = _period_check(self.ctx)

        assert outcome.status is RuleStatus.WARNING
        assert outcome.records_affected == 2
        assert outcome.vat_impact is None
        assert "this return does not carry these" in outcome.summary

    def test_the_card_for_tax_claimed_late_is_explained(self):
        bridge = recon_bridges.out_of_period_purchases(self.ctx)

        assert bridge.declared == D("9000.00")
        assert bridge.unexplained == D("0.00")
        found = {r.spec.kind: r.status for r in recon_runner.run(self.ctx)}
        assert found[bridge.kind] is ReconciliationStatus.EXPLAINED

    def test_the_rulebook_compares_the_return_with_the_periods_own_lines(self):
        for rule_id in ("VAT-MATH-021", "REC-INP-001"):
            outcome = _spec(self.ctx, rule_id)
            assert outcome.status is RuleStatus.PASSED, rule_id
            assert outcome.metrics["dated_outside_the_period"] == "9000.00"
            assert "inside the period" in outcome.metrics["compared_with"]


class TestTheReturnCarriesThem:
    def test_the_tax_on_them_is_still_priced(self):
        ctx = _purchases("24000.00")

        assert _period_check(ctx).vat_impact == D("9000.00")
        assert recon_bridges.out_of_period_purchases(ctx).unexplained == D("9000.00")
        assert _spec(ctx, "VAT-MATH-021").status is RuleStatus.PASSED


class TestTheReturnIsNeither:
    def test_a_difference_these_lines_do_not_account_for_stays_a_difference(self):
        ctx = _purchases("20000.00")

        assert _period_check(ctx).vat_impact == D("9000.00")
        for rule_id in ("VAT-MATH-021", "REC-INP-001"):
            outcome = _spec(ctx, rule_id)
            assert outcome.status is RuleStatus.EXCEPTION, rule_id
            assert outcome.failures[0].amount_sar == D("4000.00")


class TestTheSalesSide:
    def test_the_same_test_on_the_sales_register(self):
        early = _line("S-1", date(2024, 12, 28), "30000.00", "4500.00")
        inside = _line("S-2", date(2025, 2, 1), "70000.00", "10500.00")
        ctx = case(
            sales=[early, inside],
            returned=vat_return(
                amounts={"standard_rated_sales": D("70000.00"), "total_sales": D("70000.00")},
                vats={"standard_rated_sales": D("10500.00")},
            ),
        )

        assert _period_check(ctx, "SR-PER-001").vat_impact is None
        assert _spec(ctx, "VAT-MATH-020").status is RuleStatus.PASSED
