"""A check somebody turned off does not quietly disappear.

This is the second working rule applied to the one case it did not yet cover.
``PASSED`` is a statement about rows that were examined, and a rule whose
population was empty says so with the reason. A rule that never ran because
somebody switched it off is in exactly that position, and the failure mode is
worse: a green screen because the data is clean and a green screen because the
duplicate check is off look identical, and only one of them means the taxpayer
is compliant.

So the executor keeps it in the list and reports it as ``NOT_RUN``, carrying
who switched it off, when, and why. The reason is the half that matters. "The
duplicate check is off" tells an auditor reading this case a year later that
they cannot rely on it; "off because the taxpayer's system reissues invoice
numbers per branch" tells them whether that was a reasonable thing to do.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules import spec_rules  # noqa: F401 - registers every implementation
from app.rules.registry import SwitchedOff, all_rules, execute, get_rule
from tests.spec_fixtures import context, register, row

BRANCHES = SwitchedOff(
    reason="the taxpayer's system reissues invoice numbers per branch",
    by="A. Auditor",
    at=date(2025, 4, 2),
)


@pytest.fixture
def ctx():
    return context(**{DatasetKind.SALES_REGISTER.value: register([row("INV-0001"), row("INV-0002")])})


@pytest.fixture
def victim():
    """One registered rule that would otherwise run on that register."""
    for candidate in all_rules():
        if candidate.spec.requires == frozenset({DatasetKind.SALES_REGISTER}):
            return candidate
    raise AssertionError("no rule reads the sales register alone")


class TestASwitchedOffRuleIsStillInTheList:
    def test_it_is_not_dropped(self, ctx, victim):
        """Dropping it is the failure the whole guarantee exists to prevent."""
        executed = execute(ctx, [victim], switched_off={victim.spec.code: BRANCHES})
        assert [item.rule.spec.code for item in executed] == [victim.spec.code]

    def test_it_reports_not_run(self, ctx, victim):
        executed = execute(ctx, [victim], switched_off={victim.spec.code: BRANCHES})
        assert executed[0].outcome.status is RuleStatus.NOT_RUN

    def test_it_neither_passes_nor_fails(self, ctx, victim):
        executed = execute(ctx, [victim], switched_off={victim.spec.code: BRANCHES})
        assert executed[0].outcome.status is not RuleStatus.PASSED
        assert not executed[0].outcome.exceptions


class TestTheReasonTravelsWithIt:
    def test_the_summary_says_who_switched_it_off_and_why(self, ctx, victim):
        executed = execute(ctx, [victim], switched_off={victim.spec.code: BRANCHES})
        summary = executed[0].outcome.summary
        assert "A. Auditor" in summary
        assert "2025-04-02" in summary
        assert "reissues invoice numbers per branch" in summary

    def test_the_skipped_reason_says_the_same_thing(self, ctx, victim):
        """Read by coverage and by the screen, so both must carry it."""
        executed = execute(ctx, [victim], switched_off={victim.spec.code: BRANCHES})
        assert executed[0].outcome.skipped_reason == BRANCHES.says()

    def test_a_switch_with_no_reason_still_names_who(self):
        """Nothing forces a reason, and the record is still attributable."""
        bare = SwitchedOff(reason="", by="A. Auditor", at=date(2025, 4, 2))
        assert "A. Auditor" in bare.says()


class TestOnlyTheNamedCheckStops:
    def test_the_others_run(self, ctx, victim):
        others = [rule for rule in all_rules() if rule is not victim][:6]
        executed = execute(ctx, [victim, *others], switched_off={victim.spec.code: BRANCHES})
        stopped = [item for item in executed if item.outcome.skipped_reason == BRANCHES.says()]
        assert [item.rule.spec.code for item in stopped] == [victim.spec.code]

    def test_no_switch_changes_nothing(self, ctx, victim):
        """The default path is the one every caller uses today."""
        with_empty = execute(ctx, [victim], switched_off={})
        without = execute(ctx, [victim])
        assert with_empty[0].outcome.status is without[0].outcome.status
        assert with_empty[0].outcome.summary == without[0].outcome.summary

    def test_a_switch_naming_a_rule_that_is_not_running_is_inert(self, ctx, victim):
        """A stale switch does not reach a rule it does not name."""
        executed = execute(ctx, [victim], switched_off={"NO-SUCH-RULE": BRANCHES})
        assert executed[0].outcome.skipped_reason != BRANCHES.says()

    def test_the_switch_beats_a_missing_dataset(self, victim):
        """Both are reasons it did not run, and the switch is the true one.

        A rule reported as waiting on a document the auditor could send would
        send them looking for a file. It is off.
        """
        empty = context()
        assert get_rule(victim.spec.code) is not None
        executed = execute(empty, [victim], switched_off={victim.spec.code: BRANCHES})
        assert executed[0].outcome.skipped_reason == BRANCHES.says()
