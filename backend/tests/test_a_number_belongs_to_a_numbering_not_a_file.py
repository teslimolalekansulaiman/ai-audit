"""The sequence check, on a register that numbers its invoices in digits.

Two faults, and they had to be fixed together because fixing either alone is
worse than fixing neither.

**The series was read from letters only.** `INV-0413` wears its series in a
prefix; a great many systems write it in digits instead - 250300028 is year 25,
series 03, invoice 28 - and to a parser grouping on letters every one of those
carries the same empty prefix. One register of 111 invoices then grouped as a
single series running 250200374 to 251300004: a span of 1.1 million over 111
numbers, which the sparseness bound rejects. So the check declined, on a file
whose numbering is perfectly dense, and told the auditor its references were
"too far apart to be one running sequence" - true of the group it built, and
nothing to do with the taxpayer.

**An invoice number belongs to a numbering, not to a file.** Exports are issued
from the same sequence as domestic sales and kept in a schedule of their own.
Split the series correctly and read the sales register alone, and 250300030 is
missing; it is an export of SAR 80,000 sitting in the export listing. A High
finding, put to a taxpayer who issued the invoice and filed it where it
belonged - which is the finding the first fix would have manufactured.

So the population is every schedule the sales sequence runs through, and where
one of them is not on the case and the return says it should be, the gaps are
reported as a question nobody can close rather than as invoices nobody issued.
"""

from datetime import date
from decimal import Decimal

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.series import numeric_stem, spans_a_sequence

from .spec_fixtures import context, register, row, vat_return

D = Decimal
PERIOD = (date(2025, 10, 1), date(2025, 12, 31))

#: The real register's numbering: 97 domestic, 7 in the export series, 6 in
#: December's, and one credit note.
DOMESTIC = [250200374 + i for i in range(97)]
EXPORT_SERIES = [250300028, 250300029, 250300031, 250300032, 250300033, 250300034, 250300035]
DECEMBER = [251200020 + i for i in range(6)]


def sale(number: int):
    return row(str(number), invoice_date=date(2025, 11, 1))


def sales(numbers):
    return register([sale(n) for n in numbers])


def exports(numbers):
    return register([sale(n) for n in numbers], kind=DatasetKind.TAXPAYER_EXPORTS)


def outcome(*, numbers, listed=None, declares_exports=True):
    datasets = {
        DatasetKind.VAT_RETURN: vat_return(
            amounts={"exports": D("1534745.98") if declares_exports else D("0.00")}, period=PERIOD
        ),
        DatasetKind.SALES_REGISTER: sales(numbers),
    }
    if listed is not None:
        datasets[DatasetKind.TAXPAYER_EXPORTS] = exports(listed)
    ctx = context(period=PERIOD, **datasets)
    return next(o for o in run(ctx).outcomes if o.rule_id == "SEQ-001")


class TestASeriesWrittenInDigits:
    def test_the_stem_is_found_rather_than_assumed(self):
        """Four leading digits: the year and the series within it."""
        assert numeric_stem(DOMESTIC + EXPORT_SERIES + DECEMBER) == 4

    def test_a_register_that_needs_no_splitting_is_not_split(self):
        assert numeric_stem(list(range(1001, 1101))) is None

    def test_references_that_merely_end_in_digits_are_not_a_numbering(self):
        assert numeric_stem([5, 9123456, 77, 31, 940002]) is None

    def test_mixed_widths_are_not_one_numbering_written_two_ways(self):
        """Splitting those on leading digits would group them by magnitude."""
        assert numeric_stem([2502001, 250200374, 2502003, 250200375]) is None

    def test_a_single_number_is_no_sequence_to_find(self):
        assert numeric_stem([250300028]) is None

    def test_the_whole_population_was_what_the_bound_rejected(self):
        """The fault, stated as the arithmetic that produced it."""
        assert not spans_a_sequence(DOMESTIC + EXPORT_SERIES + DECEMBER)

    def test_and_every_group_it_splits_into_is_a_sequence(self):
        for part in (DOMESTIC, EXPORT_SERIES, DECEMBER):
            assert spans_a_sequence(part)


class TestTheCheckRunsWhereItUsedToDecline:
    def test_a_dense_numbering_passes_rather_than_declining(self):
        got = outcome(numbers=DOMESTIC, declares_exports=False)

        assert got.status is RuleStatus.PASSED

    def test_a_real_gap_in_one_series_is_still_found(self):
        missing = [n for n in DOMESTIC if n != 250200400]
        got = outcome(numbers=missing, declares_exports=False)

        assert got.status is RuleStatus.EXCEPTION
        assert any("250200400" in (f.evidence_ref or "") for f in got.failures)

    def test_the_basis_says_which_schedules_were_read(self):
        got = outcome(numbers=DOMESTIC, declares_exports=False)

        assert got.metrics["populations_read"] == "sales register"


class TestANumberBelongsToANumbering:
    """250300030 is absent from the sales register and present in the export
    listing. Reading one schedule reports an invoice the taxpayer issued."""

    def test_the_export_schedule_closes_the_gap(self):
        got = outcome(numbers=DOMESTIC + EXPORT_SERIES, listed=[250300030])

        assert got.status is RuleStatus.PASSED

    def test_and_the_basis_names_both(self):
        got = outcome(numbers=DOMESTIC + EXPORT_SERIES, listed=[250300030])

        assert got.metrics["populations_read"] == "sales register and export listing"

    def test_a_gap_no_schedule_fills_is_still_reported(self):
        """The export listing is read, and 250300033 is in neither."""
        short = [n for n in EXPORT_SERIES if n != 250300033]
        got = outcome(numbers=DOMESTIC + short, listed=[250300030])

        assert got.status is RuleStatus.EXCEPTION
        assert any("250300033" in (f.evidence_ref or "") for f in got.failures)


class TestAGapNobodyCanCloseIsNotAMissingInvoice:
    """Where the return declares exports and no schedule came with them, one of
    the places these invoices live has not been opened."""

    def test_the_gaps_are_withheld_rather_than_reported(self):
        got = outcome(numbers=DOMESTIC + EXPORT_SERIES, declares_exports=True)

        assert got.status is RuleStatus.NOT_RUN
        assert "may be on a schedule nobody has sent" in got.skipped_reason

    def test_it_names_the_document_that_would_settle_it(self):
        got = outcome(numbers=DOMESTIC + EXPORT_SERIES, declares_exports=True)

        assert "taxpayer_exports" in (got.blocked_fields or ())

    def test_a_return_declaring_no_exports_leaves_the_gap_standing(self):
        """Nothing else to look in, so a gap is a gap."""
        got = outcome(numbers=DOMESTIC + EXPORT_SERIES, declares_exports=False)

        assert got.status is RuleStatus.EXCEPTION

    def test_a_clean_numbering_is_not_withheld_for_a_missing_schedule(self):
        """The withholding is about gaps. A register with none has nothing that
        an absent schedule could explain, and reporting it as unrunnable would
        cost a clean answer to buy nothing."""
        got = outcome(numbers=DOMESTIC, declares_exports=True)

        assert got.status is RuleStatus.PASSED
