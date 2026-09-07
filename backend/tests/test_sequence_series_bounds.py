"""A sequence check reads the numbers present, never the ones absent.

The defect these pin took a deployed instance past a twelve-gigabyte memory
limit and had it killed on signal 9, on a pack of five files under twenty
kilobytes each. Both sequence rules found the gaps in a numbering by building
the whole range and subtracting what they had seen, so the cost was set by the
highest reference in the file rather than by how many invoices were in it.

A register numbered 1001..1200 carrying one nine-digit reference is all it
takes: the prefix is whatever precedes the trailing digits, so a reference with
no letters has an empty prefix, and every such reference is grouped into one
"series" spanning nine hundred million.

Two things have to hold, and the second matters as much as the first. The rule
must not enumerate the range - and it must not then report two hundred million
absent invoices either, because that reads as a finding about the taxpayer's
record keeping when it is an artefact of how the references were grouped.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import RegisterView, RowView, RuleContext, execute, get_rule
from app.rules.series import SPARSEST_SEQUENCE, absent_runs, missing_count, spans_a_sequence


def _row(number: int, reference: str) -> RowView:
    return RowView(
        number,
        number,
        reference,
        date(2025, 2, 1),
        "300000000000003",
        "A customer",
        "A supply",
        Decimal("1000.00"),
        Decimal("150.00"),
        Decimal("1150.00"),
        Decimal("0.15"),
    )


def _context(references: list[str]) -> RuleContext:
    rows = [_row(index, reference) for index, reference in enumerate(references, start=1)]
    return RuleContext(
        datasets={
            DatasetKind.SALES_REGISTER: RegisterView(
                dataset_id="sales", kind=DatasetKind.SALES_REGISTER, rows=rows
            )
        },
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )


class TestTheHelpers:
    def test_gaps_come_from_the_numbers_present(self):
        assert absent_runs([1, 2, 5, 6, 10]) == [(3, 4), (7, 9)]

    def test_a_dense_run_has_no_gaps(self):
        assert absent_runs([1, 2, 3]) == []

    def test_missing_is_counted_by_arithmetic(self):
        """Never by materialising the numbers to count them."""
        assert missing_count([1, 2, 5, 6, 10]) == 5
        assert missing_count([10, 900_000_000]) == 899_999_989

    def test_a_slice_of_a_longer_series_is_still_a_sequence(self):
        """One month of an annual numbering is legitimately sparse."""
        one_month = set(range(1, 101))
        assert spans_a_sequence(one_month)
        # Eight per cent present, which a tighter bound would have thrown away.
        assert spans_a_sequence(set(range(1, 101)) | {1250})

    def test_numbers_too_far_apart_are_not_a_sequence(self):
        assert not spans_a_sequence({1001, 1002, 900_000_000})

    def test_the_bound_is_stated_rather_than_implied(self):
        """The threshold is a number in the source, not a shape in the code."""
        numbers = set(range(1, 21))
        assert spans_a_sequence(numbers | {SPARSEST_SEQUENCE * len(numbers) - 20})
        assert not spans_a_sequence(numbers | {SPARSEST_SEQUENCE * (len(numbers) + 1) + 1})


class TestThePatternRule:
    """SR-SEQ-001, which took the container down."""

    @pytest.fixture
    def wide(self):
        """Twenty ordinary references and one nine-digit one, no letters.

        The shape of the register that killed the instance. Enumerating this
        range costs roughly fifty gigabytes, so a test that has not been fixed
        does not fail here - it takes the machine with it.
        """
        return _context([str(1001 + n) for n in range(20)] + ["900000000"])

    def test_it_does_not_enumerate_the_range(self, wide):
        outcome = execute(wide, [get_rule("SR-SEQ-001")])[0].outcome
        assert outcome is not None

    def test_it_declines_rather_than_claiming_the_gap(self, wide):
        """Nine hundred million absent invoices is not a finding."""
        outcome = execute(wide, [get_rule("SR-SEQ-001")])[0].outcome
        assert outcome.status is RuleStatus.NOT_RUN
        assert "prefix" in outcome.summary
        assert not outcome.exceptions

    def test_a_real_gap_in_a_real_series_is_still_reported(self):
        """The fix must not buy safety by testing less."""
        present = [f"INV-{n:05d}" for n in range(1, 31) if n not in (12, 13)]
        outcome = execute(_context(present), [get_rule("SR-SEQ-001")])[0].outcome
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["numbers_missing"] == "2"
        assert len(outcome.exceptions) == 1
        assert outcome.exceptions[0].reference == "INV-00012 to INV-00013"

    def test_an_unreadable_series_is_reported_beside_the_ones_tested(self):
        """Silence about it would read as a series with no gaps in it."""
        real = [f"INV-{n:05d}" for n in range(1, 31) if n != 12]
        outcome = execute(
            _context(real + [str(1001 + n) for n in range(20)] + ["900000000"]),
            [get_rule("SR-SEQ-001")],
        )[0].outcome
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["series_not_a_sequence"] == "1"
        assert outcome.metrics["series_tested"] == "1"
