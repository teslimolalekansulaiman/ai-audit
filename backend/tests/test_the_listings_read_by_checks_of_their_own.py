"""The purchase listings, read by checks of their own.

The exempt and reverse-charge listings were parsed, compared with their boxes,
and read by no check: a duplicate line, a line with no date, a purchase filed as
exempt on which the supplier charged tax - none of it was looked for. The
register's checks now run over each listing under its own prefix, and the ones
about tax a supplier charged ask the population whether a supplier charged any.
Where none did they decline and say so, because reporting every line of an
exempt listing as a zero-VAT purchase reports the listing's definition as a
finding about it.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind, RuleCategory, RuleStatus
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, clean, fires, register, row

D = Decimal
LISTINGS = {
    DatasetKind.EXEMPT_PURCHASES: ("EPL", RuleCategory.EXEMPT_PURCHASES, "the exempt purchases listing"),
    DatasetKind.REVERSE_CHARGE_PURCHASES: (
        "RCL",
        RuleCategory.REVERSE_CHARGE_PURCHASES,
        "the reverse-charge purchases listing",
    ),
}


def _line(number, net="1000", vat="0", **kwargs):
    defaults = dict(
        counterparty_name="Gulf Clinics",
        counterparty_tax_id=None,
        invoice_date=date(2025, 1, 15),
        amount_excl_vat=D(net),
        vat_charged=None if vat is None else D(vat),
        total_incl_vat=D(net) + (D(vat) if vat is not None else D("0")),
        supply_category=None,
    )
    defaults.update(kwargs)
    return row(number, **defaults)


def _holding(dataset, lines):
    return case(
        exempt=lines if dataset is DatasetKind.EXEMPT_PURCHASES else None,
        reverse_charge=lines if dataset is DatasetKind.REVERSE_CHARGE_PURCHASES else None,
    )


def _outcome(ctx, code):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


@pytest.fixture(params=list(LISTINGS), ids=lambda kind: kind.value)
def listing(request):
    return request.param


class TestEachListingHasTheChecks:
    def test_under_its_own_prefix_and_category(self, listing):
        prefix, category, _ = LISTINGS[listing]
        checks = [r for r in all_rules() if r.spec.code.startswith(f"{prefix}-")]
        assert {r.spec.category for r in checks} == {category}
        assert {r.spec.requires for r in checks} == {frozenset({listing})}
        codes = {r.spec.code.removeprefix(f"{prefix}-") for r in checks}
        assert {"STR-001", "CMP-001", "CMP-002", "DUP-001", "PER-001", "NIL-001", "DSC-001"} <= codes

    def test_but_not_concentration_which_a_dozen_lines_cannot_mean(self, listing):
        prefix, _, _ = LISTINGS[listing]
        assert not [r for r in all_rules() if r.spec.code == f"{prefix}-CON-001"]

    def test_a_listing_with_no_file_section_would_be_a_check_nobody_sees(self, listing):
        from app.investigation.service import _SECTIONS

        _, category, _ = LISTINGS[listing]
        assert (category, listing) in {(cat, dataset) for _, _, cat, dataset in _SECTIONS}


class TestAChecksAboutChargedTaxDeclinesByName:
    @pytest.mark.parametrize("check", ["RAT-001", "ZRO-001", "TRT-001", "CMP-003"])
    def test_and_says_which_listing_and_why(self, listing, check):
        prefix, _, label = LISTINGS[listing]
        lines = [_line("E-1", description="Clinic visit"), _line("E-2", description="Clinic visit")]
        outcome = _outcome(_holding(listing, lines), f"{prefix}-{check}")
        assert outcome.status is RuleStatus.NOT_RUN
        assert f"No supplier charged tax on a line of {label}" in outcome.skipped_reason

    def test_the_register_still_asks_them(self):
        """The guard is on the population, not on the checks: a register line
        carrying no tax is still a treatment to validate."""
        outcome = _outcome(case(purchases=[_line("P-1")]), "PR-ZRO-001")
        assert outcome.status is RuleStatus.WARNING


class TestWhatAListingAssertsIsTested:
    def test_a_line_stating_tax_a_supplier_charged_is_reported(self, listing):
        prefix, _, _ = LISTINGS[listing]
        outcome = _outcome(_holding(listing, [_line("E-1"), _line("E-2", vat="150")]), f"{prefix}-NIL-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert [e.reference for e in outcome.exceptions] == ["E-2"]
        assert outcome.metrics["tax_stated"] == "150.00"
        assert outcome.vat_impact is None, "which of the two it is, the line cannot say"

    def test_none_stated_passes_over_the_lines_that_state_a_figure(self, listing):
        prefix, _, _ = LISTINGS[listing]
        outcome = _outcome(_holding(listing, [_line("E-1"), _line("E-2")]), f"{prefix}-NIL-001")
        assert outcome.status is RuleStatus.PASSED

    def test_a_listing_with_no_tax_figure_tested_nothing_and_says_so(self, listing):
        prefix, _, _ = LISTINGS[listing]
        outcome = _outcome(_holding(listing, [_line("E-1", vat=None)]), f"{prefix}-NIL-001")
        assert outcome.status is RuleStatus.NOT_RUN

    def test_an_invoice_twice_on_a_listing_is_found(self, listing):
        prefix, _, _ = LISTINGS[listing]
        twice = [_line("E-1", invoice_date=date(2025, 1, 15)), _line("E-1", invoice_date=date(2025, 2, 15))]
        outcome = _outcome(_holding(listing, twice), f"{prefix}-DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION

    def test_a_line_outside_the_period_is_about_which_return_reports_it(self, listing):
        prefix, _, _ = LISTINGS[listing]
        late = [_line("E-1"), _line("E-2", invoice_date=date(2025, 7, 2))]
        outcome = _outcome(_holding(listing, late), f"{prefix}-PER-001")
        assert outcome.status is RuleStatus.WARNING
        assert "return" in outcome.exceptions[0].computed["note"]
        assert outcome.vat_impact is None


class TestTheFileIsDescribedAsWhatItIs:
    def test_an_all_negative_listing_is_said_about_the_listing(self):
        from app.rules.profile import ObservationKind, profile

        lines = [_line(f"E-{n}", net="-100") for n in range(6)]
        found = [o for o in profile(case(exempt=lines)) if o.kind is ObservationKind.ALL_NEGATIVE]
        assert [o.document for o in found] == [DocumentKind.EXEMPT_PURCHASES]
        assert "exempt purchases listing" in found[0].statement

    def test_a_foreign_supplier_s_own_number_is_not_a_substitution(self):
        """A supplier whose tax the buyer accounts for is not registered here,
        and how long the number its own country issued is says nothing."""
        from app.rules.profile import ObservationKind, profile

        lines = [
            _line(f"R-{n}", counterparty_tax_id=f"GB{n}", counterparty_name=f"Supplier {n}") for n in range(6)
        ]
        assert not [o for o in profile(case(reverse_charge=lines)) if o.kind is ObservationKind.ANONYMISED]

    def test_the_return_settles_a_listing_s_sign_against_its_own_box(self):
        from tests.spec_fixtures import vat_return

        lines = [_line(f"E-{n}", net="-100") for n in range(6)]
        ctx = case(exempt=lines, returned=vat_return(amounts={"exempt_purchases": D("600.00")}))
        view = ctx.register(DatasetKind.EXEMPT_PURCHASES)
        assert view.sign_settled is not None
        assert view.total_amount == D("600.00")


class TestAPurchaseTheTaxpayerFiledAsExempt:
    def test_its_input_tax_claimed_on_the_register_is_the_claim_the_rule_is_for(self):
        claimed = _line("P-1", vat="150", supply_category="Standard rated", description="Medical services")
        ctx = case(purchases=[claimed], exempt=[_line("P-1")])
        [failure] = fires(ctx, "VAT-MATH-011", 1).failures
        assert "exempt purchases listing as well" in failure.description
        assert failure.amount_sar == D("150.00")

    def test_unless_the_register_already_marks_it_non_recoverable(self):
        marked = _line("P-1", vat="150", supply_category="Standard rated", recoverable_flag=False)
        clean(case(purchases=[marked], exempt=[_line("P-1")]), "VAT-MATH-011")

    def test_a_purchase_the_listing_does_not_carry_is_read_as_before(self):
        claimed = _line("P-1", vat="150", supply_category="Standard rated", description="Office chairs")
        ctx = case(purchases=[claimed], exempt=[_line("E-9", counterparty_name="Another Clinic")])
        from tests.spec_fixtures import outcome_of

        assert outcome_of(ctx, "VAT-MATH-011").status is RuleStatus.NOT_RUN


def test_the_register_fixture_still_builds_a_listing():
    """The listing helper the tests above lean on, so a failure there reads as
    the fixture rather than as the engine."""
    view = register([_line("E-1")], DatasetKind.EXEMPT_PURCHASES)
    assert view.kind is DatasetKind.EXEMPT_PURCHASES


class TestWhatOneLineCanSay:
    def test_one_line_outside_the_period_is_a_line_not_a_file_of_another_quarter(self, listing):
        """The project company's reverse-charge listing: one service, dated the
        month before the quarter and declared in its box. The listing is this
        period's; its one line carries a timing question."""
        prefix, _, _ = LISTINGS[listing]
        outcome = _outcome(
            _holding(listing, [_line("R-1", invoice_date=date(2024, 12, 26))]), f"{prefix}-PER-001"
        )
        assert outcome.status is RuleStatus.WARNING
        assert "which quarter the file covers" not in outcome.summary
        assert [e.reference for e in outcome.exceptions] == ["R-1"]


class TestAListingIsNotMissingWhatItHasNoUseFor:
    def test_no_supplier_registration_column_is_not_a_gap_on_a_listing(self):
        """The registration supports deducting tax a supplier charged, and
        nothing on a listing of untaxed purchases is deducted."""
        from io import BytesIO

        from openpyxl import Workbook

        from app.ingest.registers import parse_register

        book = Workbook()
        sheet = book.active
        sheet.append(["Supplier Name", "Invoice No.", "Invoice Date", "Line Amount", "VAT", "Invoice Amount"])
        sheet.append(["Gulf Clinics", "E-1", date(2025, 1, 15), 1000, 0, 1000])
        buffer = BytesIO()
        book.save(buffer)
        parsed = parse_register(buffer.getvalue(), DocumentKind.EXEMPT_PURCHASES, "Sheet")

        assert parsed.error is None
        assert "vendor_vatin" not in parsed.missing_fields
