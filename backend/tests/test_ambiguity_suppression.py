"""Phase 1: a limitation of the file must not read as a finding about the taxpayer.

Written from §10 and §17 of the implementation specification, which state the
required and the forbidden result in the same breath:

    All-negative purchase dataset, sign unknown
        required:  one dataset warning
        forbidden: one critical exception per row

    Clearly anonymized IDs
        required:  dataset limitation and the incompatible rules suppressed
        forbidden: taxpayer non-compliance for every ID

    78 negative purchase rows -> one sign warning, not 78 critical exceptions

The decision behind the suppression is deliberately narrow (D1): a scrubbed
identifier makes *that row* untestable, not the rule unanswerable. A file that
scrubbed sixty of its seventy-eight leaves eighteen real ones, and those are the
rows most worth testing - they are what was left real. Suppressing the whole
rule would discard exactly them.

The sign convention is not a rule and never becomes one (D2). It is a highlight
over figures the engine carries through unchanged, because deciding that an
all-negative register means one thing rather than the other would be inventing
an accounting convention.
"""

from __future__ import annotations

from decimal import Decimal

from app.investigation.enums import RuleStatus
from app.rules.engine import run
from app.rules.profile import ObservationKind, profile

from .spec_fixtures import case, row


def scrubbed(n: int, *, real: int = 0):
    """A register of n lines, `real` of which kept genuine supplier identifiers."""
    rows = []
    for i in range(1, n + 1):
        genuine = i <= real
        rows.append(
            row(
                f"PI-{i:04d}",
                row_id=f"r{i}",
                counterparty_tax_id=f"30012345600{i:03d}" if genuine else str(i),
                counterparty_name=f"Riyadh Trading Company {i}" if genuine else chr(64 + i % 26 + 1),
            )
        )
    return rows


def outcome_for(ctx, rule_id: str):
    found = run(ctx, only=[rule_id]).outcomes
    assert found, f"{rule_id} did not run"
    return found[0]


class TestAnonymisedIdentifiers:
    """§17: anonymized IDs -> rules suppressed, not 78 findings of non-compliance."""

    def test_a_wholly_scrubbed_register_raises_no_identifier_findings(self):
        outcome = outcome_for(case(purchases=scrubbed(78)), "DATA-010")
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.failures == []

    def test_it_is_recorded_as_a_limitation_not_a_pass(self):
        """The engine's oldest guarantee still holds: nothing here is a green tick."""
        outcome = outcome_for(case(purchases=scrubbed(78)), "DATA-010")
        assert outcome.not_assessable
        assert "not a pass" in (outcome.skipped_reason or "")

    def test_the_reason_names_what_was_seen_in_the_file(self):
        outcome = outcome_for(case(purchases=scrubbed(78)), "DATA-010")
        assert "replaced before the file was sent" in (outcome.skipped_reason or "")

    def test_a_second_identifier_rule_is_suppressed_by_the_same_limitation(self):
        """One fact about the export, not one per rule that trips over it."""
        outcome = outcome_for(case(purchases=scrubbed(78)), "VAT-MATH-012")
        assert outcome.status is RuleStatus.NOT_RUN

    def test_a_rule_that_reads_something_else_is_untouched(self):
        """Suppression is scoped to the rules the limitation actually reaches."""
        assert outcome_for(case(purchases=scrubbed(78)), "DATA-014").status is RuleStatus.PASSED


class TestOnlyTheScrubbedRows:
    """D1(b): the real identifiers in a mostly-scrubbed file are still tested.

    Note the population this applies over. The limitation is established by
    prevalence - four fifths of the column - because "this export was scrubbed"
    is a claim about the file, and a handful of odd values is not evidence for
    it. Below that bar no limitation exists and every row is tested on its
    merits, which is the conservative behaviour. Above it, only the rows the
    substitution actually reached are skipped.
    """

    def test_the_rows_that_kept_real_identifiers_are_still_examined(self):
        outcome = outcome_for(case(purchases=scrubbed(78, real=8)), "DATA-010")
        assert outcome.status is not RuleStatus.NOT_RUN
        assert outcome.evaluated == 8

    def test_it_reports_how_much_of_the_population_it_could_not_assess(self):
        outcome = outcome_for(case(purchases=scrubbed(78, real=8)), "DATA-010")
        assert "70 row(s) were not tested" in outcome.metrics["not_assessable"]

    def test_below_the_prevalence_bar_nothing_is_suppressed_at_all(self):
        """A quarter of a column being odd is not evidence the file was scrubbed."""
        outcome = outcome_for(case(purchases=scrubbed(78, real=20)), "DATA-010")
        assert outcome.evaluated == 78
        assert "not_assessable" not in outcome.metrics

    def test_a_real_looking_identifier_that_is_wrong_is_still_caught(self):
        """The failure this decision exists to prevent: losing the live rows.

        The identifier here is the right length and the wrong number - which is
        what a real invalid registration looks like. A three-character value
        would be indistinguishable from the placeholders around it, and is
        correctly swept up with them.
        """
        rows = scrubbed(78, real=8)
        rows[0] = row(
            "PI-0001",
            row_id="r1",
            counterparty_tax_id="400123456700003",
            counterparty_name="Al Waha Trading Co",
        )
        outcome = outcome_for(case(purchases=rows), "DATA-010")
        assert any(f.row_id == "r1" for f in outcome.failures), [
            f.row_id for f in outcome.failures
        ]

    def test_a_file_barely_touched_is_not_treated_as_scrubbed_at_all(self):
        """Prevalence establishes the limitation. A handful of odd values does not."""
        assert ObservationKind.ANONYMISED not in {
            o.kind for o in profile(case(purchases=scrubbed(78, real=70)))
        }


class TestTheSignConventionIsNotARule:
    """D2(a): highlight it, carry the figures through, decide nothing."""

    @staticmethod
    def _negative(n: int = 78):
        return [
            row(
                f"PI-{i:04d}",
                row_id=f"n{i}",
                amount_excl_vat=Decimal("-1000.00"),
                vat_charged=Decimal("-150.00"),
                total_incl_vat=Decimal("-1150.00"),
                counterparty_tax_id="300123456000003",
                counterparty_name=f"Riyadh Trading Company {i}",
            )
            for i in range(1, n + 1)
        ]

    @classmethod
    def _observation(cls):
        return next(
            o
            for o in profile(case(purchases=cls._negative()))
            if o.kind is ObservationKind.ALL_NEGATIVE
        )

    def test_an_all_negative_register_raises_one_observation(self):
        seen = profile(case(purchases=self._negative()))
        assert len([o for o in seen if o.kind is ObservationKind.ALL_NEGATIVE]) == 1

    def test_it_suppresses_nothing(self):
        """It explains how to read the figures; it does not decide they are wrong."""
        found = self._observation()
        assert not found.suppresses
        assert found.covers == frozenset()

    def test_it_refuses_to_say_which_convention_it_is(self):
        assert "nothing in the file says which" in self._observation().consequence

    def test_the_arithmetic_rules_still_run_over_the_negative_lines(self):
        """Carried through unchanged. A negative line that adds up still passes."""
        outcome = outcome_for(case(purchases=self._negative()), "DATA-014")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.evaluated == 78

    def test_no_rule_fires_merely_because_the_amounts_are_negative(self):
        """§17's forbidden result, stated as the test that would catch it."""
        result = run(case(purchases=self._negative()))
        raised = [o for o in result.outcomes if o.status is RuleStatus.EXCEPTION]
        assert raised == [], [f"{o.rule_id}: {o.failures[0].description}" for o in raised]


class TestTheGateThisOpens:
    """The acceptance gate: no mass false criticals from a scrubbed export."""

    def test_a_scrubbed_all_negative_register_raises_nothing_critical(self):
        rows = [
            row(
                f"PI-{i:04d}",
                row_id=f"x{i}",
                counterparty_tax_id=str(i),
                counterparty_name=chr(64 + i % 26 + 1),
                amount_excl_vat=Decimal("-1000.00"),
                vat_charged=Decimal("-150.00"),
                total_incl_vat=Decimal("-1150.00"),
            )
            for i in range(1, 79)
        ]
        result = run(case(purchases=rows))
        raised = [o for o in result.outcomes if o.status is RuleStatus.EXCEPTION]
        assert raised == [], [f"{o.rule_id} x{o.count}" for o in raised]

    def test_and_says_why_rather_than_reporting_a_clean_file(self):
        rows = [
            row(
                f"PI-{i:04d}",
                row_id=f"x{i}",
                counterparty_tax_id=str(i),
                counterparty_name=chr(64 + i % 26 + 1),
            )
            for i in range(1, 79)
        ]
        result = run(case(purchases=rows))
        limited = [o for o in result.outcomes if o.not_assessable]
        assert limited, "a suppressed rule must still appear, saying what it could not assess"
        assert all(o.status is RuleStatus.NOT_RUN for o in limited)


class TestTwoRoundsAndNoThird:
    """The PoC implements exactly two rounds, and refuses to invent a third.

    Round 1 works from what the auditor holds and ends in a request for the
    minimum extra evidence that would settle what is open. Round 2 starts by
    asking whether the taxpayer sent it and re-tests the same issues with what
    arrived. A third has no defined meaning, and creating one silently would
    turn "we still do not know" - a real audit outcome - into an invitation to
    keep running until something changes.
    """

    def test_the_limit_is_two(self):
        from app.investigation.orchestrator import MAX_ROUNDS

        assert MAX_ROUNDS == 2

    def test_the_refusal_names_the_outcome_to_record_instead(self):
        """A refusal that only says no leaves the auditor with nowhere to go."""
        import inspect

        from app.investigation.orchestrator import run_round

        assert "further evidence" in inspect.getsource(run_round)
