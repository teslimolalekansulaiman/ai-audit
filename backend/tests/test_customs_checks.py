"""The checks a customs register gets beyond its structure and its totals.

Both directions get the same ones, so they are tested against both directions:
what differs between an import and an export is the tax, and if a check ever
reads duty or import VAT on the way out it would decline on every export file
forever. The parametrisation is what catches that.

What most of these are for is the difference between a fact about the file and a
finding about the taxpayer. A register filed by a broker, a declaration cleared
three days before the quarter began, a line invoiced in euros, a consignment
with no description - none of them is non-compliance, and every one of them
changes what a difference between this register and the return means. So each is
reported with its value and its share, and none of them concludes anything.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import case, customs_register, declaration

#: The two directions, and how a case names each. Every check below runs against
#: both, because one implementation serves both and a defect in it would
#: otherwise only be caught on whichever side happened to be tested.
DIRECTIONS = [
    pytest.param("IMP", "declarations", DatasetKind.CUSTOMS_IMPORT, id="imports"),
    pytest.param("EXP", "exports", DatasetKind.CUSTOMS_EXPORT, id="exports"),
]


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(number, *, direction="IMP", **kwargs):
    """One declaration. An export carries neither duty nor VAT."""
    if direction == "EXP":
        kwargs.setdefault("customs_duty", None)
        kwargs.setdefault("import_vat", None)
    return declaration(number, **kwargs)


def _register(lines, slot, kind, **kwargs):
    return {slot: customs_register(lines, kind, **kwargs)}


class TestThePeriod:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_inside_the_period_passes(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, declaration_date=date(2025, 2, 10))]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-PER-001")
        assert outcome.status is RuleStatus.PASSED

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_declaration_outside_the_period_is_reported_with_its_value(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix, declaration_date=date(2025, 2, 10)),
            _line("BAY-2", direction=prefix, declaration_date=date(2024, 12, 3)),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-PER-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["outside_the_period"] == "1"
        assert outcome.metrics["value_outside"] == "10000.00"
        assert outcome.exceptions[0].computed["placement"] == "before"

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_it_says_out_of_period_is_not_out_of_order(self, prefix, slot, kind):
        """The wording matters: a clearance either side of a quarter end is the
        ordinary case, and a Critical against it would be a fabricated finding."""
        lines = [_line("BAY-2", direction=prefix, declaration_date=date(2024, 12, 3))]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-PER-001")
        assert "not out of order" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_an_undated_declaration_is_counted_rather_than_dropped(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix),
            _line("BAY-2", direction=prefix, declaration_date=None),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-PER-001")
        assert outcome.metrics["undated"] == "1"

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_case_with_no_period_declines_rather_than_guessing(self, prefix, slot, kind):
        ctx = case(period=(None, None), **_register([_line("BAY-1", direction=prefix)], slot, kind))
        assert _outcome(ctx, f"{prefix}-PER-001").status is RuleStatus.NOT_RUN


class TestTheTrader:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_the_taxpayers_own_declarations_pass(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix)]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-IDN-001")
        assert outcome.status is RuleStatus.PASSED

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_the_shorter_registered_number_is_the_same_taxpayer(self, prefix, slot, kind):
        """One entity, two numbers, the shorter the start of the longer. A file
        quoting either states the same taxpayer."""
        lines = [_line("BAY-1", direction=prefix, trader_vatin="3000000000")]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-IDN-001")
        assert outcome.status is RuleStatus.PASSED

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_somebody_elses_declarations_are_reported_not_rejected(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix),
            _line("BAY-2", direction=prefix, trader_vatin="310000000000003", trader_name="Other Co"),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-IDN-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["not_the_taxpayer"] == "1"
        assert "agents" in outcome.summary, "a mismatch starts a question rather than ending one"

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_short_trader_code_is_not_read_as_the_start_of_a_tax_number(self, prefix, slot, kind):
        """Otherwise a customs system's own four-digit code matches every
        taxpayer whose number begins with the same digit."""
        lines = [_line("BAY-1", direction=prefix, trader_vatin="3001")]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-IDN-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "long enough" in outcome.skipped_reason

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_case_with_no_registration_declines(self, prefix, slot, kind):
        ctx = case(tin=None, vat_number=None, **_register([_line("B", direction=prefix)], slot, kind))
        outcome = _outcome(ctx, f"{prefix}-IDN-001")
        assert outcome.status is RuleStatus.NOT_RUN


class TestWhatCrossedTheBorder:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_described_register_passes(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix)]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-DSC-001").status is (
            RuleStatus.PASSED
        )

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_commodity_code_alone_is_enough(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, description=None, hs_code="8477.10")]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-DSC-001").status is (
            RuleStatus.PASSED
        )

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_line_saying_neither_is_reported_with_its_share(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix),
            _line("BAY-2", direction=prefix, description=" ", hs_code=None),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-DSC-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["saying_nothing"] == "1"
        assert "50.00%" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_nothing_here_reads_the_description_it_only_counts_it(self, prefix, slot, kind):
        """Arabic, English or none of the above - the check is the same."""
        lines = [_line("BAY-1", direction=prefix, description="الة لحام سفلي بأربعة خطوط")]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-DSC-001").status is (
            RuleStatus.PASSED
        )


class TestTheCommodityCodes:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_well_formed_code_passes_and_says_shape_only(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, hs_code="84771000")]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-HS-001")
        assert outcome.status is RuleStatus.PASSED
        assert "not tested here" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_malformed_code_is_reported(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, hs_code="847")]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-HS-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.exceptions[0].computed["digits"] == "3"

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_with_no_codes_declines_rather_than_passing(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, hs_code=None)]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-HS-001").status is (
            RuleStatus.NOT_RUN
        )


class TestTheAdjustments:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_with_no_negative_line_passes(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix)]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-ADJ-001").status is (
            RuleStatus.PASSED
        )

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_an_adjustment_linked_to_its_original_is_reported_as_linked(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix),
            _line("BAY-1", direction=prefix, customs_value=Decimal("-2000.00")),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-ADJ-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["without_an_original_on_this_file"] == "0"
        assert "yes" in outcome.exceptions[0].computed["original_on_this_file"]

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_an_adjustment_with_no_original_on_the_file_is_said_so(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix),
            _line("BAY-9", direction=prefix, customs_value=Decimal("-2000.00")),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-ADJ-001")
        assert outcome.metrics["without_an_original_on_this_file"] == "1"
        assert "lower the figure" in outcome.summary


class TestTheCurrency:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_invoiced_at_home_passes(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, invoice_currency="SAR")]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-FX-001").status is (
            RuleStatus.PASSED
        )

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_line_invoiced_abroad_is_reported_with_its_share(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix, invoice_currency="SAR"),
            _line("BAY-2", direction=prefix, invoice_currency="EUR"),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-FX-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["invoiced_abroad"] == "1"
        assert "conversion behind it before it has a finding" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_naming_no_currency_declines(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, invoice_currency=None)]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-FX-001").status is (
            RuleStatus.NOT_RUN
        )


class TestTheBoundary:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_declaration_at_the_edge_is_a_measurement_and_never_a_failure(
        self, prefix, slot, kind
    ):
        lines = [_line("BAY-1", direction=prefix, declaration_date=date(2025, 3, 29))]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-CUT-001")
        assert outcome.status is RuleStatus.PASSED, "an edge is not a finding"
        assert outcome.metrics["near_a_boundary"] == "1"
        assert "not a finding" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_declaration_in_the_middle_of_the_period_is_not_near_an_edge(
        self, prefix, slot, kind
    ):
        lines = [_line("BAY-1", direction=prefix, declaration_date=date(2025, 2, 14))]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-CUT-001")
        assert outcome.metrics["near_a_boundary"] == "0"


class TestTheConcentration:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_the_value_is_aggregated_by_trader_and_never_fails(self, prefix, slot, kind):
        lines = [
            _line("BAY-1", direction=prefix, trader_name="Acme", customs_value=Decimal("90000.00")),
            _line("BAY-2", direction=prefix, trader_name="Beta", customs_value=Decimal("10000.00")),
        ]
        outcome = _outcome(case(**_register(lines, slot, kind)), f"{prefix}-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["traders"] == "2"
        assert "Acme" in outcome.metrics["largest"]

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_a_register_naming_no_trader_declines(self, prefix, slot, kind):
        lines = [_line("BAY-1", direction=prefix, trader_name=None, trader_vatin=None)]
        assert _outcome(case(**_register(lines, slot, kind)), f"{prefix}-CON-001").status is (
            RuleStatus.NOT_RUN
        )


class TestWhatOnlyAnImportIsAsked:
    def test_a_register_stating_tax_throughout_passes(self):
        lines = [declaration("BAY-1")]
        assert _outcome(case(declarations=lines), "IMP-ZRO-001").status is RuleStatus.PASSED

    def test_zero_stated_and_nothing_stated_are_separated(self):
        """One says tax was not charged, the other says the file did not say."""
        lines = [
            declaration("BAY-1"),
            declaration("BAY-2", import_vat=Decimal("0.00")),
            declaration("BAY-3", import_vat=None),
        ]
        outcome = _outcome(case(declarations=lines), "IMP-ZRO-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["stating_zero_vat"] == "1"
        assert outcome.metrics["stating_no_vat_figure"] == "1"
        assert "not a finding" in outcome.summary

    def test_a_register_with_no_vat_column_declines_rather_than_reporting_it_all(self):
        """The whole file would otherwise be reported as carrying no tax, which
        is a statement about the export and not about the border."""
        register = customs_register(
            [declaration("BAY-1", import_vat=None)],
            DatasetKind.CUSTOMS_IMPORT,
            missing=["import_vat"],
        )
        outcome = _outcome(case(declarations=register), "IMP-ZRO-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "no VAT column" in outcome.skipped_reason

    def test_nothing_asks_an_export_register_the_same_question(self):
        assert get_rule("EXP-ZRO-001") is None


class TestTheTwoDirectionsStaySeparate:
    @pytest.mark.parametrize(
        "code", ["PER-001", "IDN-001", "DSC-001", "HS-001", "ADJ-001", "FX-001", "CUT-001", "CON-001"]
    )
    def test_an_import_register_answers_nothing_about_exports(self, code):
        ctx = case(declarations=[declaration("BAY-1")])
        assert _outcome(ctx, f"EXP-{code}").status is RuleStatus.NOT_RUN
        assert _outcome(ctx, f"IMP-{code}").status is not RuleStatus.NOT_RUN
