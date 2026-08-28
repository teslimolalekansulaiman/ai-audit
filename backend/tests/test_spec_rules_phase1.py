"""The spec's phase-1 rules: each one passing, each one failing.

Written against constructed data rather than the demo pack, so a rule's
behaviour is stated rather than inferred from whatever the generator happened to
plant. The tolerance edges get their own cases, because a rule that fires one
halala early is a rule an auditor learns to ignore.
"""

from datetime import date
from decimal import Decimal

import pytest

import app.rules.spec_rules.data  # noqa: F401 - registers the implementations
import app.rules.spec_rules.integrity  # noqa: F401
import app.rules.spec_rules.vat_math  # noqa: F401
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.registry import (
    LedgerAccountView,
    LedgerView,
    RegisterView,
    ReturnView,
    RowView,
    RuleContext,
)

PERIOD = (date(2025, 1, 1), date(2025, 3, 31))


def _row(number="INV-0001", **kwargs) -> RowView:
    defaults = dict(
        row_id=None,
        row_number=2,
        invoice_number=number,
        invoice_date=date(2025, 1, 15),
        counterparty_tax_id="300000000000003",
        counterparty_name="Acme Trading",
        description="Goods",
        amount_excl_vat=Decimal("1000.00"),
        vat_charged=Decimal("150.00"),
        total_incl_vat=Decimal("1150.00"),
        implied_vat_rate=Decimal("0.15"),
        original_invoice_number=None,
        supply_category="Standard rated",
        vat_rate=Decimal("0.15"),
        payment_status=None,
        recoverable_flag=None,
        non_recoverable_amount=None,
        gl_account=None,
    )
    defaults.update(kwargs)
    return RowView(**defaults)


def _register(rows, kind=DatasetKind.SALES_REGISTER) -> RegisterView:
    return RegisterView(dataset_id=None, kind=kind, rows=list(rows))


def _ctx(**datasets) -> RuleContext:
    return RuleContext(
        datasets=datasets,
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=PERIOD[0],
        period_to=PERIOD[1],
    )


def _sales(rows) -> RuleContext:
    return _ctx(**{DatasetKind.SALES_REGISTER: _register(rows)})


def _purchases(rows) -> RuleContext:
    return _ctx(**{DatasetKind.PURCHASE_REGISTER: _register(rows, DatasetKind.PURCHASE_REGISTER)})


def _both(sales, purchases) -> RuleContext:
    return _ctx(
        **{
            DatasetKind.SALES_REGISTER: _register(sales),
            DatasetKind.PURCHASE_REGISTER: _register(purchases, DatasetKind.PURCHASE_REGISTER),
        }
    )


def _outcome(ctx: RuleContext, rule_id: str):
    result = run(ctx, only=[rule_id])
    assert result.outcomes, f"{rule_id} did not run - pending: {[p.rule_id for p in result.pending]}"
    return result.outcomes[0]


def _fires(ctx: RuleContext, rule_id: str, expected: int | None = None):
    outcome = _outcome(ctx, rule_id)
    assert outcome.status is RuleStatus.EXCEPTION, f"{rule_id} passed when it should have fired"
    if expected is not None:
        assert outcome.count == expected, [f.description for f in outcome.failures]
    return outcome


def _clean(ctx: RuleContext, rule_id: str):
    outcome = _outcome(ctx, rule_id)
    assert outcome.status is RuleStatus.PASSED, [f.description for f in outcome.failures]
    return outcome


class TestDataCompleteness:
    def test_data_001_passes_on_a_complete_register(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-001")

    def test_data_001_names_what_is_missing(self):
        outcome = _fires(_both([_row(invoice_date=None, vat_charged=None)], [_row("PI-1")]), "DATA-001", 1)
        assert "invoice date" in outcome.failures[0].description
        assert "VAT amount" in outcome.failures[0].description

    def test_data_002_passes_when_the_boxes_are_populated(self):
        boxes = {
            "standard_rated_sales": Decimal("100000"),
            "total_sales": Decimal("100000"),
            "standard_rated_purchases": Decimal("50000"),
            "total_purchases": Decimal("50000"),
            "total_vat_due": Decimal("7500"),
            "net_vat_due": Decimal("7500"),
        }
        ctx = _ctx(**{DatasetKind.VAT_RETURN: ReturnView(None, boxes, dict(boxes))})
        _clean(ctx, "DATA-002")

    def test_data_002_treats_a_null_box_as_not_declared(self):
        """A blank box is not a nil declaration, and the two get different
        treatment."""
        ctx = _ctx(**{DatasetKind.VAT_RETURN: ReturnView(None, {}, {})})
        _fires(ctx, "DATA-002", 6)

    def test_data_004_passes_on_a_balanced_trial_balance(self):
        ctx = _ctx(
            **{
                DatasetKind.TRIAL_BALANCE: LedgerView(
                    None,
                    [_account("1100", debit=Decimal("250000")), _account("4000", credit=Decimal("250000"))],
                    total_debits=Decimal("250000"),
                    total_credits=Decimal("250000"),
                )
            }
        )
        _clean(ctx, "DATA-004")

    def test_data_004_reports_the_difference(self):
        ctx = _ctx(
            **{
                DatasetKind.TRIAL_BALANCE: LedgerView(
                    None,
                    [_account("1100", debit=Decimal("250000"))],
                    total_debits=Decimal("250000"),
                    total_credits=Decimal("249000"),
                )
            }
        )
        outcome = _fires(ctx, "DATA-004", 1)
        assert outcome.failures[0].amount_sar == Decimal("1000")


class TestFormatAndRange:
    def test_data_010_accepts_a_valid_ksa_vatin(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-010")

    def test_data_010_rejects_a_malformed_one(self):
        outcome = _fires(_both([_row(counterparty_tax_id="12345")], [_row("PI-1")]), "DATA-010", 1)
        assert "not a valid KSA VAT registration number" in outcome.failures[0].description

    def test_data_010_does_not_fire_on_an_absent_vatin(self):
        """A retail sale genuinely has none; DATA-021 asks that question."""
        _clean(_both([_row(counterparty_tax_id=None)], [_row("PI-1")]), "DATA-010")

    def test_data_011_accepts_a_date_inside_the_period(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-011")

    def test_data_011_catches_a_misparsed_date(self):
        outcome = _fires(_both([_row(invoice_date=date(1899, 12, 30))], [_row("PI-1")]), "DATA-011", 1)
        assert "outside the plausible range" in outcome.failures[0].description

    def test_data_011_allows_a_prior_period_line(self):
        """A register legitimately carries a prior-period credit note."""
        _clean(_both([_row(invoice_date=date(2024, 11, 1))], [_row("PI-1")]), "DATA-011")

    def test_data_013_accepts_the_standard_rate(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-013")

    def test_data_013_catches_a_wrong_rate(self):
        wrong = _row(vat_rate=Decimal("0.05"), vat_charged=Decimal("50.00"))
        outcome = _fires(_both([wrong], [_row("PI-1")]), "DATA-013", 1)
        assert "5" in outcome.failures[0].description

    def test_data_013_catches_vat_on_a_zero_rated_line(self):
        line = _row(supply_category="Zero-rated export", vat_rate=Decimal("0.15"))
        _fires(_both([line], [_row("PI-1")]), "DATA-013", 1)

    def test_data_013_ignores_a_line_with_no_stated_treatment(self):
        """Assuming standard rating would report every unlabelled row."""
        _clean(_both([_row(supply_category=None, vat_rate=None)], [_row("PI-1")]), "DATA-013")

    def test_data_014_accepts_a_line_that_adds_up(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-014")

    def test_data_014_tolerates_one_halala(self):
        """SAR 0.01 is the spec's rounding allowance, and it means inclusive."""
        _clean(_both([_row(total_incl_vat=Decimal("1150.01"))], [_row("PI-1")]), "DATA-014")

    def test_data_014_fires_at_two_halalas(self):
        _fires(_both([_row(total_incl_vat=Decimal("1150.02"))], [_row("PI-1")]), "DATA-014", 1)


class TestInvoiceCompleteness:
    def test_data_020_passes_on_a_complete_invoice(self):
        _clean(_sales([_row()]), "DATA-020")

    def test_data_020_names_the_absent_field(self):
        outcome = _fires(_sales([_row(vat_charged=None)]), "DATA-020", 1)
        assert "a VAT amount" in outcome.failures[0].description

    def test_data_021_passes_when_a_named_customer_has_a_vatin(self):
        _clean(_sales([_row()]), "DATA-021")

    def test_data_021_fires_on_a_named_customer_with_no_vatin(self):
        outcome = _fires(_sales([_row(counterparty_tax_id=None)]), "DATA-021", 1)
        assert "Acme Trading" in outcome.failures[0].description

    def test_data_021_ignores_an_unnamed_retail_sale(self):
        _clean(_sales([_row(counterparty_name=None, counterparty_tax_id=None)]), "DATA-021")

    @pytest.mark.parametrize("rule_id", ["DATA-022", "DATA-023"])
    def test_the_e_invoicing_rules_report_that_they_cannot_run(self, rule_id):
        """A register export carries neither a QR code nor a stamp.

        Reporting "0 missing" from their absence would say every invoice
        complied, when what happened is that nobody looked.
        """
        outcome = _outcome(_sales([_row()]), rule_id)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "e-invoice" in outcome.skipped_reason


class TestOutputVat:
    def test_vat_math_001_accepts_correct_output_vat(self):
        _clean(_sales([_row()]), "VAT-MATH-001")

    def test_vat_math_001_catches_a_five_percent_line(self):
        outcome = _fires(_sales([_row(vat_charged=Decimal("50.00"))]), "VAT-MATH-001", 1)
        assert outcome.failures[0].amount_sar == Decimal("100.00")

    def test_vat_math_001_tolerates_a_riyal_per_invoice(self):
        _clean(_sales([_row(vat_charged=Decimal("151.00"))]), "VAT-MATH-001")

    def test_vat_math_001_fires_just_beyond_the_tolerance(self):
        _fires(_sales([_row(vat_charged=Decimal("151.01"))]), "VAT-MATH-001", 1)

    def test_vat_math_001_reports_how_much_was_not_examined(self):
        """A register with no stated treatment leaves nothing to check, and
        saying "0 exceptions" without saying that would be misleading."""
        outcome = _clean(_sales([_row(supply_category=None)]), "VAT-MATH-001")
        assert "not_examined" in outcome.metrics

    def test_vat_math_002_checks_the_line_adds_up(self):
        _clean(_sales([_row()]), "VAT-MATH-002")
        _fires(_sales([_row(total_incl_vat=Decimal("1200.00"))]), "VAT-MATH-002", 1)

    def test_vat_math_003_zero_rated_carries_no_vat(self):
        zero = _row(supply_category="Zero-rated export", vat_charged=Decimal("0.00"))
        _clean(_sales([zero]), "VAT-MATH-003")
        _fires(_sales([_row(supply_category="Zero-rated export")]), "VAT-MATH-003", 1)

    def test_vat_math_004_exempt_carries_no_vat(self):
        exempt = _row(supply_category="Exempt", vat_charged=Decimal("0.00"))
        _clean(_sales([exempt]), "VAT-MATH-004")
        _fires(_sales([_row(supply_category="Exempt")]), "VAT-MATH-004", 1)


class TestInputVat:
    def test_vat_math_010_accepts_correct_input_vat(self):
        _clean(_purchases([_row("PI-1")]), "VAT-MATH-010")

    def test_vat_math_010_catches_an_over_claim(self):
        _fires(_purchases([_row("PI-1", vat_charged=Decimal("300.00"))]), "VAT-MATH-010", 1)

    def test_vat_math_011_blocks_recovery_on_entertainment(self):
        blocked = _row("PI-1", description="Client entertainment at a restaurant")
        outcome = _fires(_purchases([blocked]), "VAT-MATH-011", 1)
        assert outcome.failures[0].amount_sar == Decimal("150.00")

    def test_vat_math_011_accepts_a_line_already_marked_non_recoverable(self):
        """Which is exactly what the flag is for."""
        blocked = _row("PI-1", description="Client entertainment", recoverable_flag=False)
        _clean(_purchases([blocked]), "VAT-MATH-011")

    def test_vat_math_011_ignores_an_ordinary_purchase(self):
        _clean(_purchases([_row("PI-1", description="Office supplies")]), "VAT-MATH-011")

    def test_vat_math_012_requires_a_valid_supplier_vatin(self):
        _clean(_purchases([_row("PI-1")]), "VAT-MATH-012")

    def test_vat_math_012_fires_when_the_supplier_is_unidentified(self):
        outcome = _fires(_purchases([_row("PI-1", counterparty_tax_id=None)]), "VAT-MATH-012", 1)
        assert "names no supplier VAT number" in outcome.failures[0].description
        assert outcome.failures[0].amount_sar == Decimal("150.00")

    def test_vat_math_013_needs_the_split_to_be_stated(self):
        outcome = _outcome(_purchases([_row("PI-1")]), "VAT-MATH-013")
        assert outcome.status is RuleStatus.NOT_RUN

    def test_vat_math_013_catches_more_blocked_than_incurred(self):
        row = _row("PI-1", non_recoverable_amount=Decimal("200.00"))
        outcome = _fires(_purchases([row]), "VAT-MATH-013", 1)
        assert outcome.failures[0].amount_sar == Decimal("50.00")


class TestSequence:
    def test_seq_001_passes_on_an_unbroken_series(self):
        rows = [_row(f"INV-{n:04d}") for n in (1, 2, 3)]
        _clean(_sales(rows), "SEQ-001")

    def test_seq_001_reports_a_gap_as_one_finding_not_many(self):
        rows = [_row(f"INV-{n:04d}") for n in (1, 2, 6)]
        outcome = _fires(_sales(rows), "SEQ-001", 1)
        assert "3 invoice number(s) absent" in outcome.failures[0].description

    def test_seq_001_does_not_compare_across_series(self):
        """Two branches numbering independently are not a gap in each other."""
        rows = [_row("A-001"), _row("A-002"), _row("B-500"), _row("B-501")]
        _clean(_sales(rows), "SEQ-001")

    def test_seq_002_catches_a_number_reused_later(self):
        rows = [
            _row("INV-0005", invoice_date=date(2025, 1, 10)),
            _row("INV-0002", invoice_date=date(2025, 2, 10)),
        ]
        _fires(_sales(rows), "SEQ-002", 1)

    def test_seq_002_passes_when_numbers_climb_with_dates(self):
        rows = [
            _row("INV-0001", invoice_date=date(2025, 1, 10)),
            _row("INV-0002", invoice_date=date(2025, 2, 10)),
        ]
        _clean(_sales(rows), "SEQ-002")

    def test_seq_003_catches_back_dating(self):
        rows = [
            _row("INV-0001", invoice_date=date(2025, 2, 10)),
            _row("INV-0002", invoice_date=date(2025, 1, 10)),
        ]
        outcome = _fires(_sales(rows), "SEQ-003", 1)
        assert "earlier than" in outcome.failures[0].description


class TestDuplicates:
    def test_dup_001_passes_on_unique_invoices(self):
        _clean(_sales([_row("INV-0001"), _row("INV-0002")]), "DUP-001")

    def test_dup_001_catches_a_repeated_number(self):
        outcome = _fires(_sales([_row("INV-0001"), _row("INV-0001")]), "DUP-001", 1)
        assert "appears 2 times" in outcome.failures[0].description

    def test_dup_002_keys_on_more_than_the_number(self):
        """Two suppliers legitimately use the same invoice number."""
        rows = [
            _row("1001", counterparty_tax_id="300000000000003"),
            _row("1001", counterparty_tax_id="300000000000103"),
        ]
        _clean(_purchases(rows), "DUP-002")

    def test_dup_002_catches_the_same_claim_twice(self):
        rows = [_row("1001"), _row("1001")]
        _fires(_purchases(rows), "DUP-002", 1)

    def test_dup_004_catches_a_credit_note_recorded_twice(self):
        note = _row("CN-001", original_invoice_number="INV-0001")
        _fires(_sales([note, _row("CN-001", original_invoice_number="INV-0001")]), "DUP-004", 1)

    def test_dup_004_passes_with_no_credit_notes(self):
        _clean(_sales([_row()]), "DUP-004")


class TestCutOff:
    def test_cut_002_passes_inside_the_period(self):
        _clean(_both([_row()], [_row("PI-1")]), "CUT-002")

    def test_cut_002_catches_a_line_after_the_period_end(self):
        late = _row(invoice_date=date(2025, 4, 15))
        outcome = _fires(_both([late], [_row("PI-1")]), "CUT-002", 1)
        assert "after the period end" in outcome.failures[0].description

    def test_cut_005_requires_an_invoice_behind_a_claim(self):
        _clean(_purchases([_row("PI-1")]), "CUT-005")

    def test_cut_005_catches_input_vat_with_no_invoice(self):
        outcome = _fires(_purchases([_row(None)]), "CUT-005", 1)
        assert "no supplier invoice number" in outcome.failures[0].description


class TestNothingPassesWithoutData:
    """The failure mode the whole engine is arranged around."""

    def test_a_rule_with_no_document_is_never_a_pass(self):
        result = run(_ctx(), only=["DATA-001"])
        assert result.outcomes == []
        assert result.pending[0].waiting_for

    def test_every_phase_one_rule_is_implemented(self):
        from app.rules.rulebook import Phase, coverage, rulebook

        outstanding = set(coverage().unimplemented)
        phase_one = {rule.id for rule in rulebook().phase(Phase.STANDALONE)}
        assert not (phase_one & outstanding), sorted(phase_one & outstanding)


def _account(code: str, *, debit: Decimal | None = None, credit: Decimal | None = None):
    return LedgerAccountView(
        row_id=None,
        row_number=2,
        gl_account_code=code,
        account_name=f"Account {code}",
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=debit,
        period_credit=credit,
        closing_debit=debit,
        closing_credit=credit,
    )
