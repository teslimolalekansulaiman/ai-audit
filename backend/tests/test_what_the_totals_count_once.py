"""The headline figures count each thing once.

Two totals stood in front of an auditor before anything was opened, and both
counted something twice.

VAT under review summed every issue's VAT impact, and the refund was one of the
issues: the credit the taxpayer declared, carried as tax. On a refund case it
was the largest figure on the screen, and it was made of input tax that other
issues were already counting - a case whose refund was its one car purchase
added the car's tax and then the refund it produced. A refund is a position the
return states, not tax anything found wrong, so it is the issue's amount and
never its VAT.

And the sign-off message summed the open Criticals, where two rules compare the
return with the same register and compute the same difference: declared input
VAT against the register's, and recoverable input VAT against the register's
recoverable. One difference, counted for each rule that found it.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.investigation.enums import RuleStatus
from app.investigation.flags import consolidate
from app.investigation.outcome import _carried, _critical_gate
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, vat_return

D = Decimal


class TestTheRefundIsAPositionNotTax:
    @staticmethod
    def _results():
        ctx = case(returned=vat_return(amounts={}, vats={"net_vat_due": D("-50000.00")}))
        return execute(ctx, rules=[r for r in all_rules() if r.spec.code == "AN-REF-001"])

    def test_the_check_states_the_credit_as_its_amount(self):
        [executed] = self._results()

        assert executed.outcome.status is RuleStatus.WARNING
        assert executed.outcome.amount_affected == D("50000.00")

    def test_the_issue_carries_it_as_an_amount_and_no_vat(self):
        """The defect: the refund added into the VAT under review."""
        [refund] = [f for f in consolidate(self._results()) if f.definition.code == "REFUND-POSITION"]

        assert refund.amount_affected == D("50000.00")
        assert refund.vat_impact is None


def _found(amount: str, *, rule: str, document: str = "", documents=("PURCHASE_REG", "VAT_RETURN")):
    return SimpleNamespace(
        rule_id=rule, amount_sar=D(amount), document_kind=document, required_documents=list(documents)
    )


class TestTheSignOffTotalCountsADifferenceOnce:
    def test_two_rules_stating_one_comparison_count_it_once(self):
        """The defect: 4,340.06 counted for each of the two rules."""
        found = [
            _found("4340.06", rule="REC-INP-001"),
            _found("4340.06", rule="VAT-MATH-021"),
            _found("2604.75", rule="DATA-001", document="PURCHASE_REGISTER"),
        ]

        assert _carried(found) == D("6944.81")
        [blocker], _ = _critical_gate(found, confirmed=0)
        assert "carrying SAR 6,944.81" in blocker.message
        assert blocker.count == 3

    def test_the_same_figure_between_different_documents_is_two_differences(self):
        found = [
            _found("1000.00", rule="VAT-MATH-020", documents=("SALES_REG", "VAT_RETURN")),
            _found("1000.00", rule="VAT-MATH-021", documents=("PURCHASE_REG", "VAT_RETURN")),
        ]

        assert _carried(found) == D("2000.00")

    def test_the_same_amount_on_two_lines_is_two_lines(self):
        found = [
            _found("150.00", rule="VAT-MATH-012", document="PURCHASE_REGISTER"),
            _found("150.00", rule="VAT-MATH-012", document="PURCHASE_REGISTER"),
        ]

        assert _carried(found) == D("300.00")
