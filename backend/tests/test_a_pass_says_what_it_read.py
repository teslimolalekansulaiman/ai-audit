"""A green row means nothing until the reader knows what the check looked at.

The validation screen now has a tab for what passed, and a list of twenty-nine
green rows is the most dangerous thing a screen can show: it reads as a clean
bill of health and is a statement about whatever population each check happened
to reach. On the case this was built against, one of those rows was:

    PR-IMP-001   No zero-VAT purchase looks like an unreported import
                 rows examined: 0 of 78

It examined none of the register, because the population it tests was empty.
True, and not a clean bill of health.

So a result carries its rule's own statement of what it tests, beside the count
of rows it read. Looked up rather than stored, because it is a property of the
rule and not of the run.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.investigation.enums import RuleCategory, RuleStatus, Severity
from app.investigation.service import _result_out


def stored(code: str) -> SimpleNamespace:
    """One stored result, in the shape the serialiser reads it."""
    return SimpleNamespace(
        rule_code=code,
        rule_name="A rule",
        category=RuleCategory.PURCHASE,
        status=RuleStatus.PASSED,
        severity=Severity.MEDIUM,
        records_evaluated=0,
        records_affected=0,
        amount_affected=None,
        vat_impact=None,
        metrics={},
        skipped_reason=None,
        summary="Nothing to report.",
        qualified_by=[],
    )


class TestWhatTheCheckLookedAt:
    @pytest.mark.parametrize(
        "code,expected",
        [
            ("PR-BLK-001", "deductibility"),
            ("SR-ZRO-001", "zero"),
            ("PR-CON-001", "supplier"),
        ],
    )
    def test_a_result_carries_its_rules_own_statement(self, code, expected):
        assert expected in _result_out(stored(code)).what_is_checked.lower()

    def test_a_rule_the_catalogue_no_longer_holds_says_nothing(self):
        """Rather than something stale. A result written last quarter should
        read against the rule as it is now, and a code the catalogue has dropped
        has no statement to make."""
        assert _result_out(stored("XX-GONE-001")).what_is_checked == ""

    def test_the_rest_of_the_result_is_unchanged(self):
        out = _result_out(stored("PR-BLK-001"))
        assert out.rule_code == "PR-BLK-001"
        assert out.status is RuleStatus.PASSED
        assert out.records_evaluated == 0

    def test_it_is_the_pass_that_needs_it_most(self):
        """A rule that examined nothing and passed is the shape this exists for:
        the count alone reads as a verdict, and the two together read as scope."""
        out = _result_out(stored("PR-IMP-001"))
        assert out.records_evaluated == 0
        assert out.what_is_checked, "a pass over nothing must still say what it was for"
