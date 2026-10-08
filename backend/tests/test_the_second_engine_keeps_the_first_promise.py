"""A pass over nothing is not a pass, on either engine.

Working rule 2 is enforced in ``app/rules/engine.py``: ``passed()`` and
``failures()`` return NOT_RUN on an empty population. The platform registry
has a ``passed()`` of its own, and it did not. Three of its rules returned a
pass over an empty population - "No rows to analyse.", "No zero-VAT sales to
establish.", "No line on this register to read." - with "rows examined: 0"
beside it, which is the exact screen the rule exists to prevent: a green row
that is a statement about nothing. One of them carried a comment saying the
guard was already there.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import RuleStatus
from app.rules import engine
from app.rules.registry import examined_nothing, get_rule, passed

from .spec_fixtures import case, row


class TestThePlatformRegistry:
    def test_a_pass_over_nothing_is_not_run(self):
        out = passed("No rows to analyse.", evaluated=0)
        assert out.status is RuleStatus.NOT_RUN
        assert out.skipped_reason and "not a pass" in out.skipped_reason

    def test_the_rules_own_sentence_is_kept_as_the_reason(self):
        out = passed("No zero-VAT sales to establish.", evaluated=0)
        assert "No zero-VAT sales to establish." in out.skipped_reason

    def test_a_pass_over_something_is_a_pass(self):
        out = passed("All lines carry an invoice number.", evaluated=3)
        assert out.status is RuleStatus.PASSED
        assert out.records_evaluated == 3

    def test_the_count_defaults_to_nothing_and_nothing_is_not_a_pass(self):
        assert passed("Looks fine.").status is RuleStatus.NOT_RUN

    def test_the_metrics_are_read_as_the_reason_and_counts_are_not(self):
        reason = examined_nothing({"credit_notes": "none in the register", "rows": "0"})
        assert "credit notes: none in the register" in reason
        assert "rows: 0" not in reason

    def test_both_engines_say_the_same_thing(self):
        assert engine.passed(0).skipped_reason == passed("").skipped_reason


class TestTheMeasuredCase:
    """Thirty purchase lines stating a value and no tax, as an untaxed listing
    does. The arithmetic and rate checks read only lines stating all three
    figures, so their populations were empty - and each reported agreement."""

    @pytest.mark.parametrize("code", ["PR-ARI-001", "PR-RAT-001"])
    def test_a_check_whose_population_is_empty_did_not_look(self, code):
        lines = [
            row(f"X-{n:02d}", amount_excl_vat=Decimal("100.00"), vat_charged=None, total_incl_vat=None)
            for n in range(30)
        ]
        out = get_rule(code).evaluate(case(purchases=lines))
        assert out.status is RuleStatus.NOT_RUN, out.summary
        assert out.records_evaluated == 0


class TestARuleOverAnEmptyRegister:
    def test_a_concentration_over_no_rows_did_not_look(self):
        """The rule that said "No rows to analyse." and passed."""
        rule = get_rule("PR-CON-001")
        assert rule is not None
        out = rule.evaluate(case(purchases=[]))
        assert out.status is RuleStatus.NOT_RUN
        assert out.records_evaluated == 0
        assert "No rows to analyse." in (out.skipped_reason or "")
