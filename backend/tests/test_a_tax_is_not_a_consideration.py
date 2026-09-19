"""Two figures of different kinds, added together, make a figure of no kind.

The purchase reconciliation card on a school's case read:

    The purchase register adds up to a different figure from the one on the return   High
    Amount affected   1,314,900.00
    VAT impact          171,508.68

1,314,900.00 is 1,143,391.32 plus 171,508.68 - the unexplained purchase value
plus the unexplained input tax, added. It is larger than either thing it was
made of, it is not a consideration and it is not a tax, and an auditor ranking
the case by exposure ranks it on that.

Both bridges reported their difference into ``amount_affected``, because the
field was filled the same way whichever kind of figure the bridge measured. A
VAT bridge's unexplained figure is tax, it is reported as tax one line down, and
the flag that reads both purchase bridges added the two.

The other half is the sign. The VAT aggregation already took magnitudes, for the
stated reason that an understatement and an overstatement are two problems and
not one smaller one. The amount aggregation took the signed sum, so two
differences pointing opposite ways cancelled towards nothing - on the register
that exposed this, one of them was negative.
"""

from decimal import Decimal

from app.investigation.enums import RuleStatus
from app.investigation.flags import consolidate
from app.rules.registry import ExecutedRule, RuleOutcome, get_rule

from .spec_fixtures import case, row, vat_return


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _case_that_does_not_reconcile():
    """A purchase register and a return that disagree about both figures."""
    rows = [
        row(
            f"PI-{n:04d}",
            amount_excl_vat=Decimal("1000.00"),
            vat_charged=Decimal("150.00"),
            total_incl_vat=Decimal("1150.00"),
        )
        for n in range(1, 6)
    ]
    return case(
        purchases=rows,
        returned=vat_return(
            amounts={"total_purchases": Decimal("40000.00")},
            vats={"standard_rated_purchases": Decimal("6000.00")},
        ),
    )


class TestEachBridgeReportsItsOwnKind:
    def test_a_value_bridge_reports_a_consideration_and_no_tax(self):
        outcome = _outcome(_case_that_does_not_reconcile(), "RC-PUR-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.amount_affected is not None
        assert outcome.vat_impact is None

    def test_a_tax_bridge_reports_a_tax_and_no_consideration(self):
        """It used to report the same number in both, which is what let them be
        added together one layer up."""
        outcome = _outcome(_case_that_does_not_reconcile(), "RC-PUR-002")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact is not None
        assert outcome.amount_affected is None

    def test_the_row_keeps_its_own_figure_for_ranking(self):
        """Withheld from the rule's total, not from the exception - that figure
        is what ranks the row when a sample is drawn."""
        outcome = _outcome(_case_that_does_not_reconcile(), "RC-PUR-002")
        assert outcome.exceptions[0].amount is not None

    def test_the_tax_bridge_still_reports_a_figure(self):
        """The property the limitation machinery turns on. A finding with a VAT
        impact and no amount still puts money in front of an auditor."""
        assert _outcome(_case_that_does_not_reconcile(), "RC-PUR-002").reports_a_figure


def _fired(code: str, *, amount: Decimal | None, vat: Decimal | None) -> ExecutedRule:
    rule = get_rule(code)
    assert rule is not None
    return ExecutedRule(
        rule=rule,
        outcome=RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{code} fired",
            records_evaluated=1,
            amount_affected=amount,
            vat_impact=vat,
        ),
    )


def _purchase_flag(*fired: ExecutedRule):
    found = [flag for flag in consolidate(list(fired)) if flag.definition.code == "PURCHASE-RECON"]
    assert found, "the purchase reconciliation flag did not form"
    return found[0]


class TestWhatTheFlagAddsUp:
    def test_the_two_purchase_bridges_are_not_added_to_each_other(self):
        flag = _purchase_flag(
            _fired("RC-PUR-001", amount=Decimal("1143391.32"), vat=None),
            _fired("RC-PUR-002", amount=None, vat=Decimal("171508.68")),
        )
        assert flag.amount_affected == Decimal("1143391.32")
        assert flag.vat_impact == Decimal("171508.68")

    def test_the_total_is_never_larger_than_what_it_is_made_of(self):
        flag = _purchase_flag(
            _fired("RC-PUR-001", amount=Decimal("1143391.32"), vat=None),
            _fired("RC-PUR-002", amount=None, vat=Decimal("171508.68")),
        )
        assert flag.amount_affected < Decimal("1314900.00")

    def test_two_differences_pointing_opposite_ways_do_not_cancel(self):
        """A signed sum here reported two problems as almost none, and on a
        register written on the credit side one of them is always negative."""
        flag = _purchase_flag(
            _fired("RC-PUR-001", amount=Decimal("-1143391.32"), vat=None),
            _fired("RC-PUR-002", amount=Decimal("1143391.32"), vat=None),
        )
        assert flag.amount_affected == Decimal("2286782.64")


class TestTheSalesSideIsTheSame:
    def test_the_output_vat_bridge_reports_no_consideration_either(self):
        rows = [
            row(
                "SI-0001",
                amount_excl_vat=Decimal("1000.00"),
                vat_charged=Decimal("150.00"),
                total_incl_vat=Decimal("1150.00"),
            )
        ]
        ctx = case(
            sales=rows,
            returned=vat_return(
                amounts={"standard_rated_sales": Decimal("50000.00")},
                vats={"standard_rated_sales": Decimal("7500.00")},
            ),
        )
        outcome = _outcome(ctx, "RC-SAL-002")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.amount_affected is None
        assert outcome.vat_impact is not None
