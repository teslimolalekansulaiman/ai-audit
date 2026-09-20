"""Every line outside the period is one fact about the file, not one per row.

A school's case raised:

    Invoices dated outside the period appear in this period's register
    Medium · 133 record(s) · VAT impact SAR 96,201.15

133 is 55 plus 78 - every row of both registers - and SAR 96,201.15 is
10,446.81 plus 85,754.34, which is every riyal of VAT on both of them. A
taxpayer does not mis-allocate a hundred and thirty-three transactions and every
riyal of tax in one quarter. A file and a case describe different quarters, and
there is exactly one question to ask about that: is the wrong register attached,
or does the case state the wrong period.

Reported per row it buried that one question under a screen of rows, and then
priced it. The finding carried the taxpayer's own VAT to a screen headed "at
stake", where an auditor reads a number that is not at stake at all.

So a register that does not overlap the period at all is reported once, with the
span the register actually runs and the period it was read against, and with no
amount and no VAT impact - because nothing here is tax at risk until somebody
says which of the two things is wrong.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.investigation.enums import RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import case, row

#: The period the fixtures audit.
PERIOD = (date(2025, 1, 1), date(2025, 3, 31))

#: The two register sides. One implementation serves both, and a defect tested
#: on one survives on the other.
SIDES = [
    pytest.param("SR-PER-001", "sales", id="sales"),
    pytest.param("PR-PER-001", "purchases", id="purchases"),
]


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(number: str, when: date | None, amount: str = "1000.00"):
    value = Decimal(amount)
    return row(
        number,
        invoice_date=when,
        amount_excl_vat=value,
        vat_charged=value * Decimal("0.15"),
        total_incl_vat=value * Decimal("1.15"),
    )


def _another_quarter(count: int = 5):
    """A register whose every line sits in the quarter after the one audited."""
    return [_line(f"INV-{n:04d}", date(2025, 4, n)) for n in range(1, count + 1)]


class TestAFileAndACaseThatDisagree:
    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_register_that_does_not_overlap_is_reported_once(self, code, slot):
        outcome = _outcome(case(**{slot: _another_quarter(5)}, period=PERIOD), code)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 1, "one cause, not one finding per row"

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_it_names_the_span_the_register_actually_runs(self, code, slot):
        rows = [_line("INV-0001", date(2025, 4, 2)), _line("INV-0002", date(2025, 6, 28))]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)
        assert outcome.metrics["register_runs"] == "2025-04-02 to 2025-06-28"
        assert outcome.metrics["period_under_audit"] == "2025-01-01 to 2025-03-31"
        assert "begins after the period ends" in outcome.summary

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_register_ending_before_the_period_says_so(self, code, slot):
        rows = [_line("INV-0001", date(2024, 9, 2)), _line("INV-0002", date(2024, 11, 28))]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)
        assert "ends before the period begins" in outcome.summary

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_register_straddling_the_period_is_not_a_register_from_elsewhere(self, code, slot):
        """The sentence this replaced said "does not overlap the period at all",
        which is false here and was asserted unconditionally.

        These lines run either side of the quarter with nothing inside it. The
        file is not from another period - it covers this one and has a hole
        where it should have lines, which is a different thing to ask about and
        a different thing to be wrong about.
        """
        rows = [_line("INV-0001", date(2024, 12, 1)), _line("INV-0002", date(2025, 5, 1))]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 1
        assert "spans the period without placing a single line inside it" in outcome.summary
        assert "does not overlap" not in outcome.summary

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_it_offers_both_readings_rather_than_choosing(self, code, slot):
        """Which of the two is wrong is not in the file, and deciding would be
        inventing the answer to the only question worth asking."""
        outcome = _outcome(case(**{slot: _another_quarter()}, period=PERIOD), code)
        assert "not the register for the period under audit" in outcome.summary
        assert "the case states the wrong period" in outcome.summary

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_it_prices_nothing(self, code, slot):
        """The figure that reached a screen headed 'at stake' was the taxpayer's
        own VAT for the quarter, every riyal of it."""
        outcome = _outcome(case(**{slot: _another_quarter()}, period=PERIOD), code)
        assert outcome.amount_affected is None
        assert outcome.vat_impact is None

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_the_figures_are_still_there_to_read(self, code, slot):
        """Withheld from the exposure, not from the auditor."""
        outcome = _outcome(case(**{slot: _another_quarter(2)}, period=PERIOD), code)
        assert outcome.metrics["value_on_this_register"] == "2000.00"
        assert outcome.metrics["vat_on_this_register"] == "300.00"


class TestWhatIsStillReportedPerRow:
    @pytest.mark.parametrize("code,slot", SIDES)
    def test_some_lines_outside_is_still_a_finding_about_those_lines(self, code, slot):
        rows = [
            _line("INV-0001", date(2025, 2, 10)),
            _line("INV-0002", date(2024, 12, 3)),
            _line("INV-0003", date(2025, 3, 30)),
        ]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 1
        assert outcome.exceptions[0].computed["invoice_date"] == "2024-12-03"
        assert outcome.amount_affected == Decimal("1000.00")

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_register_inside_the_period_passes(self, code, slot):
        rows = [_line("INV-0001", date(2025, 2, 10))]
        assert _outcome(case(**{slot: rows}, period=PERIOD), code).status is RuleStatus.PASSED


class TestWhatItCannotDo:
    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_register_carrying_no_dates_declines_rather_than_passing(self, code, slot):
        rows = [_line("INV-0001", None), _line("INV-0002", None)]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "carries an invoice date" in outcome.skipped_reason

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_a_case_stating_no_period_says_it_is_the_case_that_is_silent(self, code, slot):
        """The period is the case's. Reading it off the VAT return meant every
        cut-off check declined whenever no return had been uploaded."""
        outcome = _outcome(case(**{slot: [_line("INV-0001", date(2025, 2, 10))]}, period=(None, None)), code)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "This case states no audit period" in outcome.skipped_reason

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_the_dated_lines_are_the_population_not_the_whole_file(self, code, slot):
        """Rows with no date were never tested, and counting them as examined is
        the false pass the engine exists to prevent."""
        rows = [_line("INV-0001", date(2025, 2, 10)), _line("INV-0002", None)]
        assert _outcome(case(**{slot: rows}, period=PERIOD), code).records_evaluated == 1


class TestThePictureDrawnFromThesePairs:
    """The keys the period strip reads, pinned where they are written.

    The strip on the issue panel places each offending invoice against the
    period, because the question behind eleven dates in a table is whether this
    is a handful of late invoices or a whole file filed against the wrong
    quarter. It reads three keys out of each exception's `computed` bag -
    `invoice_date`, `period_from`, `period_to` - and draws nothing at all when
    it cannot find them.

    That is the right behaviour for a check the picture does not apply to, and
    it is exactly wrong as a response to a rename: the strip would vanish and
    no test would notice. There is no test runner on the frontend, so the
    contract is held here, at the end that writes it.
    """

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_each_exception_carries_what_places_it_on_a_timeline(self, code, slot):
        rows = [_line("INV-0001", date(2024, 12, 20)), _line("INV-0002", date(2025, 2, 10))]
        outcome = _outcome(case(**{slot: rows}, period=PERIOD), code)

        assert outcome.status is RuleStatus.WARNING
        computed = outcome.exceptions[0].computed
        for key in ("invoice_date", "period_from", "period_to"):
            assert key in computed, (
                f"{code} stopped writing '{key}'; the period strip on the issue panel reads it "
                "and silently draws nothing without it"
            )

    @pytest.mark.parametrize("code,slot", SIDES)
    def test_the_dates_are_written_in_a_form_a_date_parser_accepts(self, code, slot):
        """`Date.parse` in the browser, so ISO. A date written any other way
        places the point nowhere and takes the whole strip with it."""
        rows = [_line("INV-0001", date(2024, 12, 20)), _line("INV-0002", date(2025, 2, 10))]
        computed = _outcome(case(**{slot: rows}, period=PERIOD), code).exceptions[0].computed

        assert computed["invoice_date"] == "2024-12-20"
        assert computed["period_from"] == str(PERIOD[0])
        assert computed["period_to"] == str(PERIOD[1])
