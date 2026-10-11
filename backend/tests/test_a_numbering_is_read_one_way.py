"""Every check that reads an invoice numbering reads it the same way.

The grouping was written twice - once for the pattern rule, once for the spec
rules - and only one copy learned that a series can be written in digits. So on
one register, read by one engine:

* the pattern check declined, calling a dense numbering "a prefix, not a
  numbering", and the chat - handed the check that declined - worked the series
  out for itself and had its whole answer withheld for quoting figures nobody
  measured;
* the gap check named an absent invoice by writing the series in front of a
  number that already began with it, so 250200400 was reported as 2502250200400,
  an invoice nobody ever issued;
* the two order checks put the export series in among the domestic one, and
  every export dated between two domestic invoices became a High finding of
  back-dating.

All synthetic: numbers shaped like the register that exposed it, never the
register itself.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.registry import execute, get_rule
from app.rules.series import read

from .spec_fixtures import context, register, row, vat_return

D = Decimal
PERIOD = (date(2025, 10, 1), date(2025, 12, 31))

#: Year 25, series 02, a running number: the domestic numbering.
DOMESTIC = [250200374 + n for n in range(40)]
#: Year 25, series 03: exports, issued from their own series.
EXPORTS = [250300028 + n for n in range(24)]


def _sale(number, *, on=date(2025, 11, 1), **kwargs):
    return row(str(number), invoice_date=on, **kwargs)


def _context(numbers, *, listed=None, declares_exports=False, kind=DatasetKind.SALES_REGISTER):
    datasets = {
        DatasetKind.VAT_RETURN: vat_return(
            amounts={"exports": D("1000000.00") if declares_exports else D("0.00")}, period=PERIOD
        ),
        kind: register([_sale(n) for n in numbers], kind=kind),
    }
    if listed is not None:
        datasets[DatasetKind.TAXPAYER_EXPORTS] = register(
            [_sale(n) for n in listed], kind=DatasetKind.TAXPAYER_EXPORTS
        )
    return context(period=PERIOD, **datasets)


def _pattern(ctx, code="SR-SEQ-001"):
    return execute(ctx, [get_rule(code)])[0].outcome


def _spec(ctx, rule_id):
    return next(outcome for outcome in run(ctx).outcomes if outcome.rule_id == rule_id)


class TestTheReading:
    def test_a_numbering_written_in_digits_is_split_on_its_stem(self):
        numbering = read(str(n) for n in DOMESTIC + EXPORTS)

        assert [series.name for series in numbering.series] == ["2502", "2503"]
        assert numbering.of("250300030").name == "2503"

    def test_a_number_keeps_its_stem(self):
        """The stem is how the numbers were grouped, not text to write in front
        of them again."""
        (domestic,) = read(str(n) for n in DOMESTIC if n != 250200400).series

        assert domestic.reference(250200400) == "250200400"

    def test_an_absent_number_is_padded_the_way_the_series_pads(self):
        (series,) = read(f"INV-{n:04d}" for n in (1, 2, 4)).series

        assert series.reference(3) == "INV-0003"
        assert series.reference(4) == "INV-0004"

    def test_letters_still_separate_series(self):
        numbering = read(["A-001", "A-002", "B-500", "B-501"])

        assert [series.name for series in numbering.series] == ["A-", "B-"]

    def test_a_reference_with_no_running_number_is_counted_not_dropped(self):
        numbering = read(["A/B/C", "INV-0001", "  ", None])

        assert numbering.unnumbered == 1
        assert numbering.of("A/B/C") is None

    def test_a_caller_can_ask_for_a_running_number_rather_than_a_day(self):
        """2025-01-15 is a date; read with no floor, it is invoice 15."""
        assert read(["2025-01-15", "2025-01-16"], shortest=3).series == ()
        assert read(["2025-01-15", "2025-01-16"], shortest=3).unnumbered == 2


class TestThePatternCheckRunsOnADigitNumbering:
    def test_it_runs_where_it_used_to_decline(self):
        got = _pattern(_context(DOMESTIC + EXPORTS))

        assert got.status is RuleStatus.PASSED, got.skipped_reason
        assert got.metrics["series_tested"] == "2"
        assert "2502: 250200374 to 250200413, 40 present" in got.metrics["series"]

    def test_a_gap_is_named_as_the_taxpayer_writes_it(self):
        got = _pattern(_context([n for n in DOMESTIC if n != 250200400] + EXPORTS))

        assert got.status is RuleStatus.WARNING
        (gap,) = got.exceptions
        assert gap.reference == "250200400"
        assert gap.computed["series"] == "2502"
        assert gap.computed["series_range"] == "250200374 to 250200413"

    def test_the_export_listing_is_read_on_the_sales_side(self):
        """An export issued from the sales sequence is not an absent invoice."""
        got = _pattern(_context([n for n in DOMESTIC + EXPORTS if n != 250300030], listed=[250300030]))

        assert got.status is RuleStatus.PASSED
        assert got.metrics["populations_read"] == "sales register and export listing"

    def test_a_gap_where_exports_are_declared_and_unlisted_says_where_it_may_be(self):
        got = _pattern(_context([n for n in DOMESTIC + EXPORTS if n != 250300030], declares_exports=True))

        assert got.status is RuleStatus.WARNING
        assert "no export listing is attached" in got.summary

    def test_the_purchase_side_does_not_read_the_sales_exports(self):
        ctx = _context(DOMESTIC, listed=[250200500], kind=DatasetKind.PURCHASE_REGISTER)

        got = _pattern(ctx, "PR-SEQ-001")

        assert got.metrics["populations_read"] == "purchase register"

    def test_the_check_reads_the_files_the_chat_reads(self):
        """One declaration of which files share a numbering. The chat's lookup
        reads it; the check reads the same pair, and the two cannot drift."""
        from app.rules.populations import file_name, numbered_with

        got = _pattern(_context(DOMESTIC + EXPORTS, listed=[250300099]))

        shared = " and ".join(file_name(kind) for kind in numbered_with(DatasetKind.SALES_REGISTER))
        assert got.metrics["populations_read"] == shared


class TestWhatThePatternCheckDidNotCoverIsSaid:
    def test_a_short_series_is_reported_beside_a_pass(self):
        """Silence about it reads as a series with no gaps in it."""
        got = _pattern(_context(DOMESTIC + [251200020, 251200021, 251200023]))

        assert got.status is RuleStatus.PASSED
        assert got.metrics["series_too_short"] == "1"
        assert got.metrics["invoices_in_short_series"] == "3"
        assert "Not tested" in got.summary

    def test_declining_names_how_long_the_longest_series_was(self):
        got = _pattern(_context([f"INV-{n:04d}" for n in range(1, 6)]))

        assert got.status is RuleStatus.NOT_RUN
        assert "long enough" in got.skipped_reason
        assert "holds 5 invoice(s)" in got.skipped_reason


class TestTheGapCheckNamesARealInvoice:
    def test_an_absent_number_is_not_its_stem_written_twice(self):
        got = _spec(_context([n for n in DOMESTIC if n != 250200400] + EXPORTS), "SEQ-001")

        assert got.status is RuleStatus.EXCEPTION
        (failure,) = got.failures
        assert failure.evidence_ref == "250200400"
        assert "2502250200400" not in failure.description
        assert failure.detail["series"] == "2502"

    def test_a_padded_series_keeps_its_padding(self):
        got = _spec(_context(["INV-0001", "INV-0002", "INV-0004"]), "SEQ-001")

        (failure,) = got.failures
        assert failure.evidence_ref == "INV-0003"


class TestTheOrderChecksReadTheSameSeries:
    """An export dated between two domestic invoices is not out of order."""

    def _interleaved(self):
        start = date(2025, 10, 1)
        rows = [_sale(n, on=start + timedelta(days=2 * i)) for i, n in enumerate(DOMESTIC)]
        rows += [_sale(n, on=start + timedelta(days=2 * i + 1)) for i, n in enumerate(EXPORTS)]
        return context(
            period=PERIOD,
            **{
                DatasetKind.VAT_RETURN: vat_return(amounts={"exports": D("0.00")}, period=PERIOD),
                DatasetKind.SALES_REGISTER: register(rows),
            },
        )

    def test_numbers_do_not_go_back_when_each_series_climbs(self):
        assert _spec(self._interleaved(), "SEQ-002").status is RuleStatus.PASSED

    def test_dates_do_not_go_back_when_each_series_climbs(self):
        assert _spec(self._interleaved(), "SEQ-003").status is RuleStatus.PASSED

    def test_a_real_reset_inside_one_series_is_still_found(self):
        """The fix must not buy quiet by testing less."""
        start = date(2025, 10, 1)
        rows = [_sale(n, on=start + timedelta(days=i)) for i, n in enumerate(DOMESTIC)]
        rows.append(_sale(250200380, on=date(2025, 12, 30)))
        ctx = context(
            period=PERIOD,
            **{
                DatasetKind.VAT_RETURN: vat_return(amounts={"exports": D("0.00")}, period=PERIOD),
                DatasetKind.SALES_REGISTER: register(rows),
            },
        )

        got = _spec(ctx, "SEQ-002")

        assert got.status is RuleStatus.EXCEPTION
