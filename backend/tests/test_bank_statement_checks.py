"""What a bank statement is asked before anything is reconciled against it.

The failure these guard against is not a wrong answer. It is a reconciliation
run against a file that was short a fortnight, held a month twice, or used one
column for both directions - each of which produces a difference that looks
exactly like undeclared revenue and is nothing of the kind.

So most of what is tested here is that the engine says what it could not do.
A statement that states no balances cannot be walked, a statement of nine lines
has no distribution, and a file whose reference column is the bank's own posting
code cannot be grouped by payer. Every one of those has to report that it
declined and why, because a check that quietly passes on a file it could not
read is the false pass the whole engine is built to avoid.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.investigation.enums import RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import bank, bank_line, case


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(day: int, *, deposit=None, withdrawal=None, **kwargs):
    """One transaction on a day of the quarter the fixtures audit."""
    return bank_line(
        row_number=day,
        transaction_date=date(2025, 1, 1) + timedelta(days=day - 1),
        deposit_amount=Decimal(deposit) if deposit is not None else None,
        withdrawal_amount=Decimal(withdrawal) if withdrawal is not None else None,
        **kwargs,
    )


def _ordinary(count=20):
    """A plainly unremarkable statement: one receipt a day, all alike."""
    return [
        _line(day, deposit="1000.00", description=f"Receipt {day}", counterparty_ref=f"CP-{day:03d}")
        for day in range(1, count + 1)
    ]


class TestWhenThereIsNothingToRead:
    """Every check declines the same way, and says which document it wanted."""

    @pytest.mark.parametrize(
        "code",
        [
            "BNK-STR-001",
            "BNK-PER-001",
            "BNK-BAL-001",
            "BNK-SGN-001",
            "BNK-CMP-001",
            "BNK-DUP-001",
            "BNK-DUP-002",
            "BNK-REV-001",
            "BNK-PAR-001",
            "BNK-GAP-001",
            "BNK-EXT-001",
            "BNK-CON-001",
        ],
    )
    def test_no_statement_means_not_run_with_a_reason(self, code):
        outcome = _outcome(case(sales=[]), code)
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.skipped_reason

    @pytest.mark.parametrize("code", ["BNK-STR-001", "BNK-PER-001", "BNK-DUP-001"])
    def test_an_empty_statement_is_not_a_clean_one(self, code):
        outcome = _outcome(case(statement=[]), code)
        assert outcome.status is RuleStatus.NOT_RUN


class TestTheShapeOfTheFile:
    def test_a_complete_export_passes_and_says_what_it_had(self):
        outcome = _outcome(case(statement=_ordinary()), "BNK-STR-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["transactions"] == "20"

    def test_an_absent_column_is_reported_as_a_fact_about_the_file(self):
        statement = bank(_ordinary(), missing=["counterparty_ref"])
        outcome = _outcome(case(statement=statement), "BNK-STR-001")
        assert outcome.status is RuleStatus.WARNING
        assert "counterparty ref" in outcome.summary
        assert outcome.metrics["fields_absent"] == "1"

    def test_a_column_nothing_reads_is_reported_too(self):
        statement = bank(_ordinary(), unmapped=["Branch code"])
        outcome = _outcome(case(statement=statement), "BNK-STR-001")
        assert outcome.status is RuleStatus.WARNING
        assert "Branch code" in outcome.summary

    def test_whether_the_file_states_its_balances_is_on_the_record(self):
        """The one thing that decides whether the walk can run at all."""
        without = _outcome(case(statement=_ordinary()), "BNK-STR-001")
        assert without.metrics["states_opening_balance"] == "no"
        with_them = _outcome(
            case(statement=bank(_ordinary(), opening=Decimal("0.00"), closing=Decimal("20000.00"))),
            "BNK-STR-001",
        )
        assert with_them.metrics["states_opening_balance"] == "yes"


class TestTheStatementCoversThePeriod:
    def test_a_statement_short_at_the_end_is_reported_not_reconciled(self):
        """The defect this exists for: the shortfall reads as undeclared sales."""
        outcome = _outcome(case(statement=_ordinary(30)), "BNK-PER-001")
        assert outcome.status is RuleStatus.WARNING
        assert "short" in outcome.summary
        assert outcome.metrics["audit_to"] == "2025-03-31"

    def test_a_full_quarter_passes(self):
        lines = [_line(1, deposit="1000.00"), _line(90, deposit="1000.00")]
        outcome = _outcome(case(statement=lines), "BNK-PER-001")
        assert outcome.status is RuleStatus.PASSED

    def test_transactions_with_no_date_are_counted_rather_than_dropped(self):
        lines = [*_ordinary(1), _line(90, deposit="5.00"), bank_line(transaction_date=None)]
        outcome = _outcome(case(statement=lines), "BNK-PER-001")
        assert outcome.metrics["undated"] == "1"

    def test_a_case_with_no_period_declines_rather_than_guessing_one(self):
        ctx = case(statement=_ordinary(), period=(None, None))
        assert _outcome(ctx, "BNK-PER-001").status is RuleStatus.NOT_RUN


class TestTheWalk:
    def test_a_statement_stating_no_balances_declines(self):
        """Most exports. Declining is the honest answer, not a pass."""
        outcome = _outcome(case(statement=_ordinary()), "BNK-BAL-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "opening or a closing" in outcome.skipped_reason

    def test_a_statement_that_walks_passes(self):
        statement = bank(_ordinary(), opening=Decimal("500.00"), closing=Decimal("20500.00"))
        outcome = _outcome(case(statement=statement), "BNK-BAL-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["difference"] == "0.00"

    def test_a_statement_missing_lines_does_not_walk(self):
        statement = bank(_ordinary(), opening=Decimal("500.00"), closing=Decimal("23500.00"))
        outcome = _outcome(case(statement=statement), "BNK-BAL-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.amount_affected == Decimal("3000.00")
        assert "missing" in outcome.summary

    def test_a_line_stating_no_amount_is_not_counted_as_a_zero(self):
        """Absent is not zero, and the count of such lines is reported."""
        statement = bank(
            [*_ordinary(3), bank_line(deposit_amount=None, withdrawal_amount=None)],
            opening=Decimal("0.00"),
            closing=Decimal("3000.00"),
        )
        outcome = _outcome(case(statement=statement), "BNK-BAL-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["lines_stating_no_amount"] == "1"


class TestTheSigns:
    def test_one_direction_each_passes(self):
        assert _outcome(case(statement=_ordinary()), "BNK-SGN-001").status is RuleStatus.PASSED

    def test_a_line_carrying_both_columns_has_not_said_which_way_it_went(self):
        lines = [*_ordinary(3), _line(4, deposit="500.00", withdrawal="500.00")]
        outcome = _outcome(case(statement=lines), "BNK-SGN-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["both_directions"] == "1"

    def test_a_negative_amount_means_one_column_carries_both_directions(self):
        lines = [*_ordinary(3), _line(4, deposit="-500.00")]
        outcome = _outcome(case(statement=lines), "BNK-SGN-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["negative_amounts"] == "1"


class TestWhatEachLineStates:
    """Date and amount. What a movement *was* is BNK-DSC-001, which every other
    transaction-level document gets too - this used to test all three under one
    verdict, so a line missing only its narrative was reported by a rule that
    never said which of the three was absent."""

    def test_a_complete_statement_passes(self):
        assert _outcome(case(statement=_ordinary()), "BNK-CMP-001").status is RuleStatus.PASSED

    def test_incomplete_lines_are_counted_and_valued(self):
        """The count alone reads as trivial; the value is what says otherwise."""
        # Built directly rather than through `_line`, which always dates a row.
        undated = bank_line(
            row_number=4,
            transaction_date=None,
            deposit_amount=Decimal("90000.00"),
            description="Receipt 4",
        )
        lines = [*_ordinary(3), undated]
        outcome = _outcome(case(statement=lines), "BNK-CMP-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["incomplete"] == "1"
        assert outcome.metrics["value_of_incomplete_lines"] == "90000.00"

    def test_a_line_stating_no_description_is_left_to_the_check_that_owns_it(self):
        """Rule 4, at the level of the check. Two rules both reporting a blank
        narrative would be two findings of one cause under two names."""
        lines = [*_ordinary(3), _line(4, deposit="90000.00", description="   ")]
        assert _outcome(case(statement=lines), "BNK-CMP-001").status is RuleStatus.PASSED
        assert _outcome(case(statement=lines), "BNK-DSC-001").status is RuleStatus.WARNING


class TestDuplicates:
    def test_a_clean_statement_passes(self):
        assert _outcome(case(statement=_ordinary()), "BNK-DUP-001").status is RuleStatus.PASSED

    def test_a_month_appended_to_itself_is_found(self):
        lines = _ordinary(5)
        outcome = _outcome(case(statement=[*lines, *lines]), "BNK-DUP-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["value_repeated"] == "5000.00"

    def test_the_same_amount_on_different_days_is_not_a_duplicate(self):
        assert _outcome(case(statement=_ordinary()), "BNK-DUP-001").status is RuleStatus.PASSED

    def test_a_differing_narration_is_a_near_duplicate_and_is_never_collapsed(self):
        first = _line(3, deposit="750.00", description="Transfer in", counterparty_ref="REF-9")
        second = _line(3, deposit="750.00", description="TRF IN 0003", counterparty_ref="REF-9")
        outcome = _outcome(case(statement=[*_ordinary(2), first, second]), "BNK-DUP-002")
        assert outcome.status is RuleStatus.WARNING
        assert "decides" in outcome.summary
        assert _outcome(case(statement=[*_ordinary(2), first, second]), "BNK-DUP-001").status is (
            RuleStatus.PASSED
        ), "an exact-duplicate check must not claim a near one"


class TestPairsAndReversals:
    def test_an_amount_paid_straight_back_is_a_reversal(self):
        lines = [
            *_ordinary(5),
            _line(6, deposit="4000.00", description="Receipt"),
            _line(7, withdrawal="4000.00", description="Returned"),
        ]
        outcome = _outcome(case(statement=lines), "BNK-REV-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["pairs"] == "1"
        assert outcome.amount_affected == Decimal("4000.00")

    def test_an_equal_amount_a_month_later_is_not_a_reversal(self):
        lines = [_line(1, deposit="4000.00"), _line(45, withdrawal="4000.00")]
        assert _outcome(case(statement=lines), "BNK-REV-001").status is RuleStatus.PASSED

    def test_one_withdrawal_pairs_with_one_deposit_and_no_more(self):
        """Without this a single payment out matches every equal payment in."""
        lines = [
            _line(1, deposit="2000.00"),
            _line(2, deposit="2000.00"),
            _line(3, deposit="2000.00"),
            _line(3, withdrawal="2000.00"),
        ]
        outcome = _outcome(case(statement=lines), "BNK-REV-001")
        assert outcome.metrics["pairs"] == "1"

    def test_money_that_goes_back_to_the_same_name_is_a_paired_movement(self):
        lines = [
            _line(1, deposit="9000.00", counterparty_ref="ACME"),
            _line(4, withdrawal="9000.00", counterparty_ref="ACME"),
        ]
        outcome = _outcome(case(statement=lines), "BNK-PAR-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["pairs"] == "1"

    def test_money_that_goes_back_to_a_different_name_is_not_paired(self):
        lines = [
            _line(1, deposit="9000.00", counterparty_ref="ACME"),
            _line(4, withdrawal="9000.00", counterparty_ref="BETA"),
        ]
        assert _outcome(case(statement=lines), "BNK-PAR-001").status is RuleStatus.PASSED

    def test_a_statement_with_no_counterparty_column_declines_rather_than_passing(self):
        outcome = _outcome(case(statement=[_line(1, deposit="10.00")]), "BNK-PAR-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "counterparty" in outcome.skipped_reason


class TestTheMeasurements:
    """Produced for an auditor to read. None of them is a finding."""

    def test_a_gap_is_measured_against_the_accounts_own_rhythm(self):
        lines = [*_ordinary(20), _line(89, deposit="1000.00"), _line(90, deposit="1000.00")]
        outcome = _outcome(case(statement=lines), "BNK-GAP-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["typical_gap_days"] == "1"
        assert "page short" in outcome.summary

    def test_too_few_transactions_to_have_a_rhythm_declines(self):
        outcome = _outcome(case(statement=_ordinary(4)), "BNK-GAP-001")
        assert outcome.status is RuleStatus.NOT_RUN

    def test_an_extreme_movement_is_measured_against_the_median(self):
        lines = [*_ordinary(20), _line(21, deposit="500000.00")]
        outcome = _outcome(case(statement=lines), "BNK-EXT-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["median_transaction"] == "1000.00"
        assert outcome.metrics["transactions_reported"] == "1"

    def test_a_flat_account_reports_no_extreme(self):
        assert _outcome(case(statement=_ordinary()), "BNK-EXT-001").status is RuleStatus.PASSED

    def test_too_few_transactions_for_a_distribution_declines(self):
        outcome = _outcome(case(statement=_ordinary(5)), "BNK-EXT-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "too few" in outcome.skipped_reason

    def test_concentration_is_a_measurement_and_never_a_failure(self):
        lines = [
            _line(1, deposit="90000.00", counterparty_ref="ACME"),
            _line(2, deposit="1000.00", counterparty_ref="BETA"),
        ]
        outcome = _outcome(case(statement=lines), "BNK-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["counterparties"] == "2"
        assert outcome.metrics["top_share_percent"] == "100.00"

    def test_receipts_with_no_payer_are_reported_beside_the_figure(self):
        """Otherwise the concentration describes the file, not the business."""
        lines = [
            _line(1, deposit="90000.00", counterparty_ref="ACME"),
            _line(2, deposit="60000.00", counterparty_ref=None),
        ]
        outcome = _outcome(case(statement=lines), "BNK-CON-001")
        assert outcome.metrics["receipts_without_a_name"] == "1"
        assert outcome.metrics["value_without_a_name"] == "60000.00"

    def test_a_statement_of_payments_only_has_no_payer_to_aggregate(self):
        outcome = _outcome(case(statement=[_line(1, withdrawal="100.00")]), "BNK-CON-001")
        assert outcome.status is RuleStatus.NOT_RUN
