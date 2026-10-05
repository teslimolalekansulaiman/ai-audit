"""A finding that called a line "inside the period" fifteen months before it began.

On a case whose stated period was 2026-09-20 to 2026-10-02 and whose register
ran through 2025, the cut-off check reported:

    Cut-off: 18 transactions carrying SAR 138,542.51        High

    Purchase line BILL/2025/06/0001 is dated 2025-06-01, inside the period,
    but its description names 2025-05 - outside it.

The line is dated fifteen months before the period starts. On the same screen
the reconciliation said every one of the 78 purchase lines fell outside that
period. Both statements were about the same register and one of them was false.

CUT-002 asks a narrow question: is a line invoiced inside the period for a
supply that happened outside it - a deferred tax point. It tested one end only,
``invoice_date > period_to``. Everything earlier fell through to the narrative
check, which is written for lines that *are* in the period, and described them
as such. A line dated before the period is not a deferred tax point at all; it
is a cut-off question, and the cut-off checks already report it. Saying it twice
would breach rule 4 even if the second saying were true, and it was not.

So those lines are set aside here - counted and named, never silently, because
a line nobody tested must not be counted as examined. What the rule was built
to find is untouched: both genuine findings still fire.
"""

from datetime import date
from decimal import Decimal

import pytest

import app.rules.spec_rules  # noqa: F401 - rules register on import
from app.investigation.enums import RuleStatus
from app.rules.engine import run

from .spec_fixtures import case, row, vat_return

PERIOD = (date(2025, 1, 1), date(2025, 3, 31))


def outcome(rows, period=PERIOD):
    for found in run(case(purchases=rows, returned=vat_return(), period=period)).outcomes:
        if found.rule_id == "CUT-002":
            return found
    raise AssertionError("CUT-002 did not report at all")


def line(reference, when, description, amount="1000.00"):
    value = Decimal(amount)
    return row(
        reference,
        invoice_date=when,
        description=description,
        amount_excl_vat=value,
        vat_charged=value * Decimal("0.15"),
        total_incl_vat=value * Decimal("1.15"),
    )


class TestTheSentenceThatWasNotTrue:
    def test_a_line_before_the_period_raises_nothing_here(self):
        """The eighteen findings, and the exposure they carried."""
        found = outcome(
            [
                line("BILL/2025/06/0001", date(2024, 6, 1), "Consulting for May 2024"),
                line("BILL/2025/02/0002", date(2025, 2, 10), "Consulting"),
            ]
        )
        assert found.status is RuleStatus.PASSED
        assert found.failures == []

    def test_it_is_not_counted_as_a_line_that_was_examined(self):
        """Rule 2. Setting a line aside and then counting it as tested is the
        false pass this engine exists to prevent, one layer down."""
        found = outcome(
            [
                line("A", date(2024, 6, 1), "Consulting for May 2024"),
                line("B", date(2024, 7, 1), "Consulting for June 2024"),
                line("C", date(2025, 2, 10), "Consulting"),
            ]
        )
        assert found.evaluated == 1, "only the line inside the period was tested"

    def test_it_says_how_many_it_set_aside_and_why(self):
        """Silence here would be indistinguishable from a register with nothing
        in it, which is the whole complaint against a check that does not look."""
        found = outcome(
            [
                line("A", date(2024, 6, 1), "Consulting for May 2024"),
                line("B", date(2025, 2, 10), "Consulting"),
            ]
        )
        said = found.metrics["dated_before_the_period"]
        assert "1 line(s) are dated before 2025-01-01" in said
        assert "cut-off question" in said

    def test_no_finding_ever_calls_an_out_of_period_line_inside_the_period(self):
        """The sentence itself, pinned. A rule may decide this line is worth
        reporting again one day; it may not describe it this way."""
        found = outcome(
            [
                line("A", date(2024, 6, 1), "Consulting for May 2024"),
                line("B", date(2025, 2, 10), "Consulting"),
            ]
        )
        for failure in found.failures:
            assert "inside this return period" not in failure.description


class TestTheOtherDirectionIsNotTheSameQuestion:
    """A June invoice naming August, reported as a deferred tax point.

    The narrative check asked whether the period a description names falls
    outside the one under audit, and answered yes in both directions. So a bill
    raised *ahead* of its supply came back with the sentence written for one
    raised *after* it, and the remediation this rule carries - correct the tax
    point - told an auditor to change a date that was not wrong. The tax point
    is the earliest of the triggers; on a prepayment that is the invoice, which
    is exactly what the line used.

    On the case that found it, two such lines carried SAR 92,660.79 of a SAR
    106,942.64 headline. Most of the exposure pointed the wrong way.
    """

    def test_an_invoice_raised_ahead_of_its_supply_is_not_raised(self):
        found = outcome([line("A", date(2025, 2, 10), "Annual cover from August 2025")])
        assert found.failures == []

    def test_it_is_counted_and_named_rather_than_dropped(self):
        """Rule 2. An invoice ahead of its supply is worth knowing about; it is
        simply not what this rule asks."""
        found = outcome(
            [
                line("A", date(2025, 2, 10), "Annual cover from August 2025", "30000.00"),
                line("B", date(2025, 2, 11), "Hosting renewed to November 2025", "20000.00"),
            ]
        )
        said = found.metrics["named_after_the_period"]
        assert "2 line(s) invoiced inside the period name a period after it" in said
        assert "57500.00" in said, "the gross of both, so the count carries its own figure"
        assert "is not this one" in said

    def test_the_sentence_for_the_direction_that_does_fire_says_before(self):
        """It used to say "outside it" for both, which is the word that made
        the two indistinguishable."""
        found = outcome([line("A", date(2025, 2, 10), "Retainer for December 2024")])
        assert "the supply took place in 2024-12 - before the period began" in found.failures[0].description

    def test_a_register_of_prepayments_alone_passes_rather_than_firing(self):
        found = outcome([line("A", date(2025, 2, 10), "Annual cover from August 2025")])
        assert found.status is RuleStatus.PASSED
        assert found.evaluated == 1, "it was tested; the answer is that its tax point is not deferred"

    def test_both_directions_on_one_register_are_separated(self):
        found = outcome(
            [
                line("A", date(2025, 2, 10), "Retainer for December 2024"),
                line("B", date(2025, 2, 11), "Annual cover from August 2025"),
            ]
        )
        assert len(found.failures) == 1
        assert "2024-12" in found.failures[0].description
        assert "1 line(s) invoiced inside the period" in found.metrics["named_after_the_period"]


class TestWhatTheRuleWasBuiltToFind:
    """Narrowing it must not blunt it."""

    def test_an_in_period_invoice_for_an_earlier_supply_still_fires(self):
        """The deferred tax point. This is the finding the rule exists for."""
        found = outcome([line("A", date(2025, 2, 10), "Retainer for December 2024")])
        assert found.status is RuleStatus.EXCEPTION
        assert "the supply took place in 2024-12" in found.failures[0].description
        assert "inside this return period" in found.failures[0].description, "and here it is true"

    def test_an_invoice_after_the_period_ends_still_fires(self):
        found = outcome([line("A", date(2025, 5, 2), "Consulting")])
        assert found.status is RuleStatus.EXCEPTION
        assert "falls after this return period ends" in found.failures[0].description

    def test_an_in_period_invoice_for_an_in_period_supply_passes(self):
        found = outcome([line("A", date(2025, 2, 10), "Retainer for February 2025")])
        assert found.status is RuleStatus.PASSED

    def test_a_narrative_naming_no_year_is_still_not_guessed_at(self):
        """ "for March" without a year is relative to a period the file does not
        state, and guessing which March is how a cut-off finding becomes wrong."""
        found = outcome([line("A", date(2025, 2, 10), "Retainer for March")])
        assert found.status is RuleStatus.PASSED


class TestTheCaseThatFoundIt:
    """A twelve-day period against a register that runs through the year before."""

    STATED = (date(2026, 9, 20), date(2026, 10, 2))

    @pytest.fixture
    def register(self):
        return [
            line(f"BILL/2025/{m:02d}/{n:04d}", date(2025, m, 1 + n), "Services for May 2025")
            for m in (5, 6, 7)
            for n in range(6)
        ]

    def test_none_of_the_eighteen_is_raised(self, register):
        found = outcome(register, period=self.STATED)
        assert found.failures == []

    def test_it_declines_rather_than_passing(self, register):
        """Every line is outside the period, so this rule tested none of them.
        Rule 2: a check that did not look never reports a pass."""
        found = outcome(register, period=self.STATED)
        assert found.status is RuleStatus.NOT_RUN
        assert found.evaluated == 0

    def test_and_the_declining_names_its_cause(self, register):
        """A bare "did not run" beside a register full of lines is the thing an
        auditor cannot act on."""
        found = outcome(register, period=self.STATED)
        assert "18 dated line(s) falls before 2026-09-20" in found.skipped_reason
        assert "reported by the cut-off checks, once" in found.skipped_reason
