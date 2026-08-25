"""The deterministic layer: money, rules, and what the demo pack is meant to trip.

Nothing here touches a model or a database. These are the calculations an audit
finding would ultimately rest on, so they are tested as pure functions.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.demo.pack import PLANTED, generate_pack
from app.domain.documents import DocumentKind
from app.domain.money import (
    MaterialityPolicy,
    TolerancePolicy,
    expected_vat,
    implied_rate,
    money,
    standard_rate_on,
    to_decimal,
)
from app.domain.vat_return import CORRECTION_LIMIT, TOTAL_COMPONENTS
from app.ingest.registers import parse_register
from app.investigation.enums import DatasetKind
from app.investigation.flags import DEFINITIONS_BY_CODE
from app.rules.registry import (
    RegisterView,
    RowView,
    RuleContext,
    RuleStatus,
    all_rules,
    execute,
    get_rule,
)


class TestMoney:
    def test_float_from_a_spreadsheet_keeps_the_displayed_value(self):
        """Decimal(float) carries binary noise; the sheet showed 100.10."""
        assert money(100.1) == Decimal("100.10")
        assert Decimal(100.1) != Decimal("100.10")

    def test_strings_blanks_and_junk(self):
        assert money("1,234.50") == Decimal("1234.50")
        assert money("SAR 1,234.50") == Decimal("1234.50")
        assert money("(500.00)") == Decimal("-500.00")
        assert money("") is None
        assert money(None) is None
        assert money("not a number") is None

    def test_quantisation_is_to_halalas(self):
        assert money("1.005") == Decimal("1.01")
        assert money("1.004") == Decimal("1.00")

    def test_to_decimal_leaves_precision_alone(self):
        """Rounding belongs at the boundary, not inside a running total."""
        assert to_decimal("1.005") == Decimal("1.005")

    def test_standard_rate_follows_the_period_not_today(self):
        assert standard_rate_on(date(2019, 6, 30)) == Decimal("0.05")
        assert standard_rate_on(date(2020, 6, 30)) == Decimal("0.05")
        assert standard_rate_on(date(2020, 7, 1)) == Decimal("0.15")
        assert standard_rate_on(date(2025, 3, 31)) == Decimal("0.15")

    def test_expected_vat_and_implied_rate_round_trip(self):
        assert expected_vat(Decimal("1000.00"), Decimal("0.15")) == Decimal("150.00")
        assert implied_rate(Decimal("1000.00"), Decimal("150.00")) == Decimal("0.15")
        assert implied_rate(Decimal("0.00"), Decimal("150.00")) is None


class TestTolerance:
    def test_the_rate_band_absorbs_rounding_not_a_wrong_rate(self):
        policy = TolerancePolicy()
        # 15% of 33.33 rounds to 5.00, an implied 15.0015%.
        assert policy.rate_matches(Decimal("0.150015"), Decimal("0.15"))
        assert not policy.rate_matches(Decimal("0.05"), Decimal("0.15"))

    def test_line_and_aggregate_tolerances_differ(self):
        policy = TolerancePolicy()
        assert policy.within_line(Decimal("0.02"))
        assert not policy.within_line(Decimal("0.03"))
        assert policy.within_aggregate(Decimal("1.00"))
        assert not policy.within_aggregate(Decimal("1.01"))


class TestMateriality:
    def test_percentage_applies_only_when_turnover_is_known(self):
        policy = MaterialityPolicy()
        assert policy.threshold() == Decimal("50000.00")
        # 0.5% of 2m is 10,000, which is the lower of the two.
        assert policy.threshold(Decimal("2000000.00")) == Decimal("10000.00")
        # 0.5% of 100m exceeds the absolute cap, so the cap governs.
        assert policy.threshold(Decimal("100000000.00")) == Decimal("50000.00")

    def test_materiality_is_about_magnitude_not_sign(self):
        policy = MaterialityPolicy()
        assert policy.is_material(Decimal("-60000.00"))
        assert not policy.is_material(Decimal("100.00"))
        assert not policy.is_material(None)


class TestReturnSchema:
    def test_a_total_is_never_a_component_of_itself(self):
        for total, components in TOTAL_COMPONENTS.items():
            assert total not in components, f"{total} sums itself"
            assert len(components) >= 2

    def test_correction_limit_is_the_published_one(self):
        assert money(CORRECTION_LIMIT) == Decimal("5000.00")


class TestRuleRegistry:
    def test_every_rule_declares_what_it_needs_and_why(self):
        for rule in all_rules():
            assert rule.spec.code, "a rule without a code cannot be cited"
            assert rule.spec.requires, f"{rule.spec.code} declares no inputs"
            assert rule.spec.what_is_checked, f"{rule.spec.code} does not say what it checks"

    def test_rule_codes_are_unique(self):
        codes = [rule.spec.code for rule in all_rules()]
        assert len(codes) == len(set(codes))

    def test_a_rule_whose_input_is_absent_is_not_run_never_passed(self):
        """A missing register must never read as a clean result."""
        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        executed = execute(ctx)
        assert executed, "no rules ran at all"
        assert {item.outcome.status for item in executed} == {RuleStatus.NOT_RUN}
        for item in executed:
            assert item.outcome.skipped_reason, f"{item.rule.spec.code} skipped without saying why"

    def test_the_skip_reason_names_the_missing_dataset(self):
        ctx = RuleContext(
            datasets={},
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
        )
        by_code = {item.rule.spec.code: item for item in execute(ctx)}
        sales_rule = next(r for r in all_rules() if DatasetKind.SALES_REGISTER in r.spec.requires)
        reason = by_code[sales_rule.spec.code].outcome.skipped_reason
        assert "sales" in reason.lower()

    def test_rules_run_when_their_inputs_are_present(self):
        ctx = _context_with_sales(
            [
                _row(1, "SI-0001", Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00")),
                _row(2, "SI-0002", Decimal("2000.00"), Decimal("300.00"), Decimal("2300.00")),
            ]
        )
        executed = {item.rule.spec.code: item.outcome for item in execute(ctx)}
        arithmetic = executed["SR-ARI-001"]
        assert arithmetic.status is RuleStatus.PASSED
        assert arithmetic.records_evaluated == 2

    def test_an_arithmetic_error_is_reported_per_line_with_the_numbers(self):
        ctx = _context_with_sales(
            [_row(1, "SI-0001", Decimal("1000.00"), Decimal("150.00"), Decimal("1200.00"))]
        )
        outcome = next(i.outcome for i in execute(ctx) if i.rule.spec.code == "SR-ARI-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert len(outcome.exceptions) == 1
        exception = outcome.exceptions[0]
        assert exception.reference == "SI-0001"
        # The computation is carried with the exception, so it can be re-checked.
        assert exception.computed


class TestFlagDefinitions:
    def test_every_flag_names_the_rules_that_raise_it(self):
        for definition in DEFINITIONS_BY_CODE.values():
            assert definition.contributing_rules, f"{definition.code} is raised by nothing"
            assert definition.observation, f"{definition.code} states no observation"

    def test_contributing_rules_all_exist(self):
        for definition in DEFINITIONS_BY_CODE.values():
            for code in (
                *definition.contributing_rules,
                *definition.context_rules,
                *definition.superseding_rules,
            ):
                assert get_rule(code) is not None, f"{definition.code} cites unknown rule {code}"

    def test_context_rules_are_a_subset_of_contributing_rules(self):
        """Context attaches to the flag as evidence but is excluded from amounts.

        Two checks that restate the same difference from different sources would
        otherwise double the VAT impact, so a context rule must be a
        contributing rule the aggregation then leaves out.
        """
        for definition in DEFINITIONS_BY_CODE.values():
            extra = set(definition.context_rules) - set(definition.contributing_rules)
            assert not extra, f"{definition.code} marks {extra} as context but never attaches it"

    def test_a_flag_that_cannot_be_priced_says_so(self):
        """Zero-VAT sales may be correctly zero-rated; the impact is unknown."""
        zero_vat = DEFINITIONS_BY_CODE["ZERO-VAT-TREATMENT"]
        assert zero_vat.vat_impact_calculable is False
        assert zero_vat.superseding_rules, "nothing can ever resolve this flag"


class TestDemoPack:
    @pytest.fixture(scope="class")
    @classmethod
    def pack(cls):
        return generate_pack()

    def test_generation_is_deterministic(self, pack):
        """The rows, not the bytes: openpyxl stamps the workbook with a time."""
        first = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER).rows
        second = parse_register(generate_pack().sales_register, DocumentKind.SALES_REGISTER).rows
        assert [r.invoice_number for r in first] == [r.invoice_number for r in second]
        assert [r.vat_charged for r in first] == [r.vat_charged for r in second]

    def test_registers_parse_without_mapping_confirmation(self, pack):
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        assert sales.rows, "no sales rows parsed"
        assert len(sales.rows) == 1877
        purchases = parse_register(pack.purchase_register, DocumentKind.PURCHASE_REGISTER)
        assert len(purchases.rows) == 918

    def test_the_header_is_found_below_a_title_block(self, pack):
        """Real exports carry a preamble; the header is not row one."""
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        assert sales.header_row > 0

    def test_every_planted_anomaly_is_described(self):
        """The pack documents what it plants, so a missed detection is visible."""
        assert len(PLANTED) == 14
        for key, description in PLANTED.items():
            assert description, f"{key} is planted but not described"


class TestPlantedAnomaliesAreDetected:
    """Each planted defect must surface as a rule exception, not be absorbed."""

    @pytest.fixture(scope="class")
    @classmethod
    def outcomes(cls):
        pack = generate_pack()
        sales = parse_register(pack.sales_register, DocumentKind.SALES_REGISTER)
        purchases = parse_register(pack.purchase_register, DocumentKind.PURCHASE_REGISTER)
        ctx = RuleContext(
            datasets={
                DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, sales.rows),
                DatasetKind.PURCHASE_REGISTER: _view(DatasetKind.PURCHASE_REGISTER, purchases.rows),
            },
            tolerance=TolerancePolicy(),
            materiality=MaterialityPolicy(),
            round_number=1,
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
        )
        return {item.rule.spec.code: item.outcome for item in execute(ctx)}

    @pytest.mark.parametrize(
        ("code", "expected"),
        [
            ("SR-ARI-001", 13),  # sales_arithmetic
            ("SR-RAT-001", 6),  # sales_rate
            ("SR-ZRO-001", 32),  # sales_zero_vat
            ("SR-DUP-001", 4),  # sales_duplicates
            ("SR-CMP-003", 9),  # sales_missing_tax_id
            ("SR-NEG-001", 3),  # sales_credit_notes
            ("SR-PER-001", 5),  # sales_period
            ("PR-DUP-001", 7),  # purchase_duplicates
            ("PR-ARI-001", 5),  # purchase_arithmetic
            ("PR-BLK-001", 11),  # purchase_blocked
        ],
    )
    def test_count_matches_what_was_planted(self, outcomes, code, expected):
        outcome = outcomes[code]
        assert outcome.status is not RuleStatus.NOT_RUN, f"{code} did not run"
        assert len(outcome.exceptions) == expected


def _row(number: int, invoice: str, base: Decimal, vat: Decimal, total: Decimal) -> RowView:
    return RowView(
        row_id=number,
        row_number=number,
        invoice_number=invoice,
        invoice_date=date(2025, 2, 1),
        counterparty_tax_id="310147258900103",
        counterparty_name="Najd Construction Co.",
        description="Construction materials",
        amount_excl_vat=base,
        vat_charged=vat,
        total_incl_vat=total,
        implied_vat_rate=implied_rate(base, vat),
    )


def _view(kind: DatasetKind, rows: list) -> RegisterView:
    """The same projection the orchestrator builds, from parsed rows."""
    rows = [
        row
        if isinstance(row, RowView)
        else RowView(
            row.row_number,
            row.row_number,
            row.invoice_number,
            row.invoice_date,
            row.counterparty_tax_id,
            row.counterparty_name,
            row.description,
            row.amount_excl_vat,
            row.vat_charged,
            row.total_incl_vat,
            row.implied_vat_rate,
        )
        for row in rows
    ]
    view = RegisterView(dataset_id=1, kind=kind, rows=list(rows))
    view.total_amount = sum((r.amount_excl_vat or Decimal(0) for r in rows), Decimal("0.00"))
    view.total_vat = sum((r.vat_charged or Decimal(0) for r in rows), Decimal("0.00"))
    view.total_gross = sum((r.total_incl_vat or Decimal(0) for r in rows), Decimal("0.00"))
    return view


def _context_with_sales(rows: list[RowView]) -> RuleContext:
    return RuleContext(
        datasets={DatasetKind.SALES_REGISTER: _view(DatasetKind.SALES_REGISTER, rows)},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )
