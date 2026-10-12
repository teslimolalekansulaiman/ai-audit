"""The return read line by line, and every check the return alone supports.

A box on the return used to be one figure. Box 1 on the current form is three
rows - the standard rate, the reduced rate and supplies to government bodies -
and the parser added them together and dropped the adjustment column, so the
populations that need different evidence could not be told apart. Each box now
keeps the lines it was read from; the box total is what it always was.

And a case holding only the return used to run nothing on it. The checks that
need nothing but the return now run on the return alone: a total against its
boxes, a line's tax against its rate, an untaxed line stating no tax, the tax
due against its parts, and the net against output less input. They run as
checks of the uploaded copy - a filed return is computed by the authority's own
system, so a copy that does not add up is a question about the file, never a
finding about the taxpayer.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.ingest.returns import parse_vat_return
from app.investigation.enums import RuleStatus
from app.rules import vat_return as checks
from app.rules.profile import ObservationKind, profile
from app.rules.registry import ReturnView, Subject, get_rule
from tests.return_fixtures import CONSISTENT, changed, context, workbook
from tests.spec_fixtures import case, clean, fires, not_run_for
from tests.spec_fixtures import vat_return as spec_return


class TestTheLinesAreKept:
    def test_a_box_keeps_each_line_it_was_read_from(self):
        parsed = parse_vat_return(workbook(CONSISTENT))
        lines = parsed.boxes["standard_rated_sales"].lines

        assert [line.code for line in lines] == ["1.1", "1.2", "1.3"]
        assert [line.amount for line in lines] == [
            Decimal("100000.00"),
            Decimal("20000.00"),
            Decimal("50000.00"),
        ]
        assert lines[2].label == "Sales to government bodies"

    def test_the_box_total_is_what_it_always_was(self):
        parsed = parse_vat_return(workbook(CONSISTENT))

        assert parsed.amount("standard_rated_sales") == Decimal("170000.00")
        assert parsed.vat("standard_rated_sales") == Decimal("23500.00")

    def test_a_rate_the_wording_states_is_read_and_one_it_does_not_is_not(self):
        lines = parse_vat_return(workbook(CONSISTENT)).boxes["standard_rated_sales"].lines

        assert (lines[0].rate, lines[0].rate_source) == (Decimal("0.15"), "label")
        assert (lines[1].rate, lines[1].rate_source) == (Decimal("0.05"), "label")
        # Nothing assumed: a rate filled in here would be checked against itself.
        assert (lines[2].rate, lines[2].rate_source) == (None, "")

    def test_a_rate_column_is_read_as_a_rate(self):
        head = ["No.", "Description", "Rate", "Amount (SAR)", "VAT amount (SAR)"]
        rows = [(code, label, "15%", amount, vat) for code, label, amount, _, vat in CONSISTENT]
        line = parse_vat_return(workbook(rows, head=head)).boxes["standard_rated_sales"].lines[0]

        assert (line.rate, line.rate_source) == (Decimal("0.15"), "column")
        assert line.amount == Decimal("100000.00")

    def test_the_adjustment_column_is_kept_and_is_not_the_value(self):
        rows = changed(CONSISTENT, "1.1", adjustment=-2000.00)
        box = parse_vat_return(workbook(rows)).boxes["standard_rated_sales"]

        assert box.lines[0].adjustment == Decimal("-2000.00")
        assert box.adjustment == Decimal("-2000.00")
        assert box.lines[0].amount == Decimal("100000.00")

    def test_a_form_without_an_adjustment_column_states_none_rather_than_zero(self):
        head = ["No.", "Description", "Amount (SAR)", "VAT amount (SAR)"]
        rows = [(code, label, amount, vat) for code, label, amount, _, vat in CONSISTENT]
        box = parse_vat_return(workbook(rows, head=head)).boxes["standard_rated_sales"]

        assert box.adjustment is None
        assert all(line.adjustment is None for line in box.lines)

    def test_a_box_read_before_its_lines_were_kept_stands_in_as_one_line(self):
        whole = ReturnView(
            dataset_id=None,
            amounts={"standard_rated_sales": Decimal("1000.00")},
            vats={"standard_rated_sales": Decimal("150.00")},
        )
        (line,) = whole.lines("standard_rated_sales")

        assert line.whole_box
        assert line.amount == Decimal("1000.00")
        assert whole.lines("exports") == ()


class TestWhatTheReturnAloneSupports:
    def test_every_check_of_the_copy_is_about_the_file(self):
        """A copy that does not add up is not the taxpayer's error: the filed
        return is computed by the authority's system."""
        for code in ("VR-TOT-001", "VR-TOT-002", "VR-RAT-001", "VR-NIL-001", "VR-DUE-001"):
            assert get_rule(code).spec.about is Subject.FILE, code

    def test_a_return_that_agrees_with_itself_passes_every_check(self):
        ctx = context()
        for check in (
            lambda: checks._total(ctx, "total_sales"),
            lambda: checks._total(ctx, "total_purchases"),
            lambda: checks.line_rates(ctx),
            lambda: checks.untaxed_lines(ctx),
            lambda: checks.tax_due(ctx),
        ):
            outcome = check()
            assert outcome.status is RuleStatus.PASSED, outcome.summary
        assert checks.copy_inconsistencies(ctx) == []

    def test_a_total_that_is_not_its_boxes_is_reported_with_the_difference(self):
        outcome = checks._total(context(changed(CONSISTENT, "6", amount=211000.00)), "total_sales")

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].amount == Decimal("1000.00")
        assert "uploaded copy" in outcome.summary

    def test_a_total_with_an_unstated_box_declines_and_says_which(self):
        rows = changed(CONSISTENT, "4", amount=None, vat=None, adjustment=None)
        outcome = checks._total(context(rows), "total_sales")

        assert outcome.status is RuleStatus.NOT_RUN
        assert "Box 4" in outcome.skipped_reason

    def test_a_line_whose_tax_is_not_its_rate_is_named(self):
        outcome = checks.line_rates(context(changed(CONSISTENT, "1.2", vat=3000.00)))

        assert outcome.status is RuleStatus.EXCEPTION
        (exception,) = outcome.exceptions
        assert exception.reference.startswith("Line 1.2")
        assert exception.amount == Decimal("2000.00")

    def test_a_line_stating_no_rate_is_held_to_the_standard_rate_and_says_so(self):
        outcome = checks.line_rates(context())

        assert outcome.status is RuleStatus.PASSED
        # 1.3 states no rate; so does box 8, whose wording carries none.
        assert int(outcome.metrics["assumed"]) >= 1
        assert "standard rate in force" in outcome.summary

    def test_tax_against_a_line_that_carries_none_is_reported(self):
        outcome = checks.untaxed_lines(context(changed(CONSISTENT, "5", vat=1500.00)))

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].reference.startswith("Line 5")

    def test_the_tax_due_against_its_parts(self):
        outcome = checks.tax_due(context(changed(CONSISTENT, "13", vat=9000.00)))

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].amount == Decimal("500.00")

    def test_the_tax_due_is_held_to_either_reading_of_the_reverse_charge(self):
        """Imported services are due and recoverable at once, and a copy does
        not say whether its tax due counted them twice."""
        rows = changed(CONSISTENT, "9", amount=10000.00, vat=1500.00)
        rows = changed(rows, "12", amount=115000.00, vat=16500.00)
        # Read as sales VAT less purchases VAT: 23,500 - 16,500 = 7,000.
        assert checks.tax_due(context(changed(rows, "13", vat=7000.00))).status is RuleStatus.PASSED
        # Read with the reverse charge added to the tax due as well: 8,500.
        assert checks.tax_due(context(changed(rows, "13", vat=8500.00))).status is RuleStatus.PASSED


class TestTheNetFromTheReturnAlone:
    """VAT-MATH-022 reads only the return, and declared both registers as well."""

    def test_it_runs_on_a_case_holding_only_the_return(self):
        clean(
            case(
                returned=spec_return(
                    amounts={"net_vat_due": Decimal("0.00")},
                    vats={"standard_rated_purchases": Decimal("150.00")},
                )
            ),
            "VAT-MATH-022",
        )

    def test_it_fires_on_the_return_alone(self):
        fires(
            case(
                returned=spec_return(
                    amounts={"net_vat_due": Decimal("10.00")},
                    vats={"standard_rated_purchases": Decimal("150.00")},
                )
            ),
            "VAT-MATH-022",
            1,
        )

    def test_a_sales_only_return_recomputes_from_its_sales(self):
        """No purchase VAT stated is a return with nothing on that side - not
        a reason to decline, and never a sum with nothing in it."""
        clean(case(returned=spec_return(amounts={"net_vat_due": Decimal("150.00")})), "VAT-MATH-022")

    def test_a_return_stating_no_tax_anywhere_declines(self):
        returned = ReturnView(
            dataset_id=None,
            amounts={"net_vat_due": Decimal("0.00")},
            vats={},
            period_from=date(2025, 1, 1),
            period_to=date(2025, 12, 31),
        )
        not_run_for(case(returned=returned), "VAT-MATH-022", "none of its sales or purchase boxes")

    def test_the_reverse_charge_read_into_the_tax_due_passes(self):
        clean(
            case(
                returned=spec_return(
                    amounts={"net_vat_due": Decimal("150.00")},
                    vats={
                        "imports_reverse_charge": Decimal("150.00"),
                        "standard_rated_purchases": Decimal("0.00"),
                    },
                )
            ),
            "VAT-MATH-022",
        )


class TestACopyThatDoesNotAddUp:
    def test_the_file_is_described_before_any_rule_judges_it(self):
        ctx = context(changed(CONSISTENT, "6", amount=211000.00))
        found = [entry for entry in profile(ctx) if entry.kind is ObservationKind.RETURN_DOES_NOT_ADD_UP]

        assert found, "a copy that does not add up was not described"
        assert "VAT-MATH-022" in found[0].qualifies

    def test_a_copy_that_adds_up_is_not_described_as_one_that_does_not(self):
        assert not [
            entry for entry in profile(context()) if entry.kind is ObservationKind.RETURN_DOES_NOT_ADD_UP
        ]
