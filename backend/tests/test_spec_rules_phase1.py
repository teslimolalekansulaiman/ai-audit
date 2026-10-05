"""The spec's phase-1 rules: each one passing, each one failing.

Written against constructed data rather than the demo pack, so a rule's
behaviour is stated rather than inferred from whatever the generator happened to
plant. The tolerance edges get their own cases, because a rule that fires one
halala early is a rule an auditor learns to ignore.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.registry import LedgerView, ReturnView
from tests.spec_fixtures import account as _account
from tests.spec_fixtures import clean, context, fires, outcome_of, register, tolerated
from tests.spec_fixtures import row as _row

_register = register
_ctx = context
_outcome = outcome_of
_fires = fires
_clean = clean
_tolerated = tolerated


def _sales(rows):
    return _ctx(**{DatasetKind.SALES_REGISTER: _register(rows)})


def _purchases(rows):
    return _ctx(**{DatasetKind.PURCHASE_REGISTER: _register(rows, DatasetKind.PURCHASE_REGISTER)})


def _both(sales, purchases):
    return _ctx(
        **{
            DatasetKind.SALES_REGISTER: _register(sales),
            DatasetKind.PURCHASE_REGISTER: _register(purchases, DatasetKind.PURCHASE_REGISTER),
        }
    )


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
        """Read off the accounts, not off the view's declared totals.

        It used to read ``LedgerView.total_debits``, which a test could set to
        anything - and did, to figures the accounts beneath it contradicted.
        The sum of the rows is the only number that cannot disagree with the
        rows, and it is the one an auditor would recompute by hand.
        """
        ctx = _ctx(
            **{
                DatasetKind.TRIAL_BALANCE: LedgerView(
                    None,
                    [
                        _account("1100", debit=Decimal("250000")),
                        _account("4000", credit=Decimal("249000")),
                    ],
                )
            }
        )
        outcome = _fires(ctx, "DATA-004", 2)
        assert {f.amount_sar for f in outcome.failures} == {Decimal("1000")}

    def test_data_004_names_the_tier_that_does_not_balance(self):
        """Which tier it is decides where the auditor goes. An opening tier
        that does not balance was already wrong when it was brought forward;
        a movement tier that does not is an entry made this period."""
        ctx = _ctx(
            **{
                DatasetKind.TRIAL_BALANCE: LedgerView(
                    None,
                    [
                        _account("1100", debit=Decimal("250000")),
                        _account("4000", credit=Decimal("250000"), closing_credit=Decimal("249000")),
                    ],
                )
            }
        )

        outcome = _fires(ctx, "DATA-004", 1)
        assert "closing balances do not balance" in outcome.failures[0].description
        assert outcome.failures[0].detail["tier"] == "closing balances"

    def test_data_004_checks_the_tiers_the_closing_pair_cancels(self):
        """The defect this rule had, and the arithmetic that hid it.

        Closing is opening plus movement, so the closing pair balances exactly
        when the other two are wrong by equal and opposite amounts - here an
        opening brought forward 50,000 light against a period over-debited by
        the same. Reading only the closing pair, which is what the rule did on
        any export carrying one, reported a clean trial balance over two broken
        tiers. Both are now found, and the closing pair still agrees.
        """
        ctx = _ctx(
            **{
                DatasetKind.TRIAL_BALANCE: LedgerView(
                    None,
                    [
                        _account(
                            "1100",
                            debit=Decimal("250000"),
                            opening_debit=Decimal("50000"),
                            closing_debit=Decimal("300000"),
                        ),
                        _account(
                            "4000",
                            credit=Decimal("200000"),
                            opening_credit=Decimal("100000"),
                            closing_credit=Decimal("300000"),
                        ),
                    ],
                )
            }
        )

        outcome = _fires(ctx, "DATA-004", 2)

        assert [f.detail["tier"] for f in outcome.failures] == ["opening balances", "period movements"]
        assert {f.amount_sar for f in outcome.failures} == {Decimal("50000")}
        # The pair that used to be the whole check, agreeing throughout.
        assert "closing" not in " ".join(f.detail["tier"] for f in outcome.failures)

    def test_data_004_does_not_run_where_the_file_states_no_figures_at_all(self):
        """Summing columns no account carries gives zero on both sides, and
        reporting that zero equals zero is the pass that never looked."""
        ctx = _ctx(**{DatasetKind.TRIAL_BALANCE: LedgerView(None, [_account("1100")])})

        outcome = _outcome(ctx, "DATA-004")

        assert outcome.status is RuleStatus.NOT_RUN
        assert "nothing to balance" in outcome.skipped_reason


class TestFormatAndRange:
    def test_data_010_accepts_a_valid_ksa_vatin(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-010")

    def test_data_010_rejects_a_malformed_one(self):
        outcome = _fires(_both([_row(counterparty_tax_id="12345")], [_row("PI-1")]), "DATA-010", 1)
        assert "15 digits beginning and ending with 3" in outcome.failures[0].description

    def test_data_010_does_not_fire_on_an_absent_vatin(self):
        """A retail sale genuinely has none; DATA-021 asks that question."""
        _clean(_both([_row(counterparty_tax_id=None)], [_row("PI-1")]), "DATA-010")

    def test_data_011_accepts_a_date_inside_the_period(self):
        _clean(_both([_row()], [_row("PI-1")]), "DATA-011")

    def test_data_011_catches_a_misparsed_date(self):
        outcome = _fires(_both([_row(invoice_date=date(1899, 12, 30))], [_row("PI-1")]), "DATA-011", 1)
        assert "Nothing in this audit should be dated outside" in outcome.failures[0].description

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

    def test_data_014_reports_a_halala_as_tolerated_rather_than_exact(self):
        """SAR 0.01 is the spec's rounding allowance, and it means inclusive."""
        _tolerated(_both([_row(total_incl_vat=Decimal("1150.01"))], [_row("PI-1")]), "DATA-014")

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

    def test_data_021_says_so_when_no_line_names_a_customer(self):
        """An unnamed cash sale is out of scope, so the rule tested nothing.

        Reporting a pass here would say the customer identification on this
        register was checked and was fine, when no line carried a customer at
        all.
        """
        outcome = _outcome(_sales([_row(counterparty_name=None, counterparty_tax_id=None)]), "DATA-021")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "nothing was tested" in outcome.skipped_reason

    @pytest.mark.parametrize("rule_id", ["DATA-022", "DATA-023"])
    def test_the_e_invoicing_rules_report_that_they_cannot_run(self, rule_id):
        """A register export carries neither a QR code nor a stamp.

        Reporting "0 missing" from their absence would say every invoice
        complied, when what happened is that nobody looked.
        """
        outcome = _outcome(_sales([_row()]), rule_id)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "e-invoice" in outcome.skipped_reason


class TestHowATreatmentIsRecognised:
    """A supply column that says just the rate is an ordinary export.

    ``\b`` sits between a word character and a non-word one, so a trailing one
    after ``%`` demanded a word character *after* the percent sign. ``\b15%\b``
    would not match a category of "15%" but did match "15%x" - so a register
    written that way read as stating no treatment at all, and every rate check
    quietly skipped it while reporting a clean pass.
    """

    @pytest.mark.parametrize(
        ("category", "zero", "standard"),
        [
            ("0%", True, False),
            ("15%", False, True),
            ("0 %", True, False),
            ("15 %", False, True),
            ("Zero rated", True, False),
            ("Standard rated", False, True),
            ("Export", True, False),
            ("صفر", True, False),
            ("أساسي", False, True),
        ],
    )
    def test_a_rate_written_as_a_percentage_is_a_treatment(self, category, zero, standard):
        from app.rules.spec_rules.support import is_standard_rated, is_zero_rated

        assert is_zero_rated(category) is zero, category
        assert is_standard_rated(category) is standard, category

    @pytest.mark.parametrize("category", ["150%", "0%1", "115%", "standardise"])
    def test_a_number_that_merely_contains_the_rate_is_not_one(self, category):
        from app.rules.spec_rules.support import is_standard_rated, is_zero_rated

        assert not is_zero_rated(category), category
        assert not is_standard_rated(category), category

    def test_the_rate_check_actually_examines_such_a_register(self):
        """The consequence: these rows were being passed over, not checked."""
        rows = [
            _row("INV-1", supply_category="15%", vat_charged=Decimal("50.00")),
            _row("INV-2", supply_category="15%"),
        ]
        outcome = _fires(_sales(rows), "VAT-MATH-001", 1)
        assert outcome.evaluated == 2, "both rows are in scope, not skipped as unlabelled"
        assert "not_examined" not in outcome.metrics

    def test_a_zero_rated_line_written_as_a_percentage_is_checked(self):
        rows = [_row("INV-1", supply_category="0%", vat_charged=Decimal("150.00"))]
        _fires(_sales(rows), "VAT-MATH-003", 1)


class TestHowARateIsWritten:
    """The wording an auditor reads, not the repr of a Decimal."""

    def test_a_whole_percentage_has_no_exponent(self):
        """Decimal.normalize turns 10.00 into 1E+1, which reached the screen."""
        from app.rules.spec_rules.data import _percent

        assert _percent(Decimal("0.10")) == "10%"
        assert _percent(Decimal("0.15")) == "15%"
        assert _percent(Decimal("1")) == "100%"

    def test_a_fractional_rate_keeps_what_matters(self):
        from app.rules.spec_rules.data import _percent

        assert _percent(Decimal("0.055")) == "5.5%"
        assert _percent(Decimal("0.1525")) == "15.25%"

    def test_nil_and_absent_read_differently(self):
        from app.rules.spec_rules.data import _percent

        assert _percent(Decimal("0")) == "0%"
        assert _percent(None) == "no rate"

    def test_the_rate_reaches_the_finding_in_that_form(self):
        rows = [_row(supply_category="Standard rated", vat_rate=Decimal("0.10"))]
        outcome = _fires(_sales(rows), "DATA-013", 1)
        assert "10%" in outcome.failures[0].description
        assert "E+" not in outcome.failures[0].description


class TestOutputVat:
    def test_vat_math_001_accepts_correct_output_vat(self):
        _clean(_sales([_row()]), "VAT-MATH-001")

    def test_vat_math_001_catches_a_five_percent_line(self):
        outcome = _fires(_sales([_row(vat_charged=Decimal("50.00"))]), "VAT-MATH-001", 1)
        assert outcome.failures[0].amount_sar == Decimal("100.00")

    def test_vat_math_001_reports_a_riyal_as_tolerated_rather_than_exact(self):
        _tolerated(_sales([_row(vat_charged=Decimal("151.00"))]), "VAT-MATH-001")

    def test_vat_math_001_fires_just_beyond_the_tolerance(self):
        _fires(_sales([_row(vat_charged=Decimal("151.01"))]), "VAT-MATH-001", 1)

    def test_vat_math_001_tests_an_unlabelled_line_against_the_lawful_rates(self):
        """The gap a real register exposed, and the second half of closing it.

        With no supply category column nothing is labelled standard rated. The
        first version of this check examined no rows and reported a pass, which
        was the bug. The second reported NOT_RUN, which was honest but left a
        whole register untested. Now the arithmetic decides: a supply is
        standard rated, zero rated, exempt or out of scope, and only the first
        carries VAT - so an unlabelled line agrees with the standard rate, or
        with nil, or with neither.
        """
        _clean(_sales([_row(supply_category=None)]), "VAT-MATH-001")
        outcome = _fires(
            _sales([_row(supply_category=None, vat_charged=Decimal("75.00"))]),
            "VAT-MATH-001",
            1,
        )
        assert outcome.failures[0].detail["basis"] == "derived"

    def test_vat_math_001_still_reports_a_line_it_could_not_rate_at_all(self):
        """A line with no taxable amount states no rate to test. Never a pass."""
        outcome = _outcome(
            _sales([_row(supply_category=None, amount_excl_vat=None, vat_charged=None)]),
            "VAT-MATH-001",
        )
        assert outcome.status is RuleStatus.NOT_RUN
        assert "no rate could be tested" in outcome.skipped_reason

    def test_vat_math_001_says_which_basis_each_line_was_tested_on(self):
        """A pass over stated treatments and a pass over inferred ones differ."""
        rows = [_row("INV-1"), _row("INV-2", supply_category=None)]
        outcome = _clean(_sales(rows), "VAT-MATH-001")
        assert outcome.evaluated == 2
        assert "1 line(s) tested against the treatment they state" in outcome.metrics["stated_treatment"]
        assert "1 line(s) state no treatment" in outcome.metrics["derived_treatment"]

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

    def test_vat_math_011_says_so_when_no_purchase_is_blocked_or_exempt(self):
        """No blocked purchase means the blocked-expense rule tested nothing."""
        outcome = _outcome(_purchases([_row("PI-1", description="Office supplies")]), "VAT-MATH-011")
        assert outcome.status is RuleStatus.NOT_RUN

    def test_vat_math_012_requires_a_valid_supplier_vatin(self):
        _clean(_purchases([_row("PI-1")]), "VAT-MATH-012")

    def test_vat_math_012_fires_when_the_supplier_is_unidentified(self):
        outcome = _fires(_purchases([_row("PI-1", counterparty_tax_id=None)]), "VAT-MATH-012", 1)
        assert "names no VAT number for the supplier" in outcome.failures[0].description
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
        assert "skips 3 number(s)" in outcome.failures[0].description

    def test_seq_001_does_not_compare_across_series(self):
        """Two branches numbering independently are not a gap in each other."""
        rows = [_row("A-001"), _row("A-002"), _row("B-500"), _row("B-501")]
        _clean(_sales(rows), "SEQ-001")

    def test_seq_002_catches_a_number_reused_later(self):
        rows = [
            _row("INV-0005", invoice_date=date(2025, 1, 10)),
            _row("INV-0002", invoice_date=date(2025, 2, 10)),
        ]
        outcome = _fires(_sales(rows), "SEQ-002", 1)
        assert outcome.failures[0].evidence_ref in {"INV-0002", "INV-0005"}

    def test_one_misplaced_invoice_is_one_finding_not_a_cascade(self):
        """A running maximum blames everything after the anomaly instead of it.

        0012 dated in January raises the maximum to 12, and then 0001 to 0011 -
        every one correctly placed - each read as "below 12 already used". One
        back-dated document produced eleven findings, ten of them naming an
        innocent invoice.
        """
        rows = [_row("INV-0012", invoice_date=date(2025, 1, 5))]
        rows += [_row(f"INV-{n:04d}", invoice_date=date(2025, 2, n)) for n in range(1, 12)]
        outcome = _fires(_sales(rows), "SEQ-002", 1)
        assert outcome.failures[0].evidence_ref == "INV-0012", [f.evidence_ref for f in outcome.failures]
        assert "does not fit its date" in outcome.failures[0].description

    def test_a_register_with_no_parseable_series_is_not_a_pass(self):
        rows = [_row("A/B/C"), _row("X-Y-Z")]
        outcome = _outcome(_sales(rows), "SEQ-002")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "series" in outcome.skipped_reason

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
        assert "earlier than its place in the numbering" in outcome.failures[0].description
        assert outcome.failures[0].evidence_ref in {"INV-0001", "INV-0002"}, "one invoice, named"

    def test_a_handful_of_inversions_are_listed_one_by_one(self):
        """Short enough to work through, so the auditor gets the invoices."""
        rows = [_row(f"INV-{n:04d}", invoice_date=date(2025, 3, 1)) for n in range(1, 16)]
        rows.append(_row("INV-0016", invoice_date=date(2025, 1, 5)))
        rows.append(_row("INV-0017", invoice_date=date(2025, 1, 6)))
        outcome = _fires(_sales(rows), "SEQ-003", 2)
        assert {f.evidence_ref for f in outcome.failures} == {"INV-0016", "INV-0017"}

    def test_a_wholly_unordered_series_is_one_finding_not_a_thousand(self):
        """When the file genuinely has no order, that is one fact about the file.

        Dates running backwards against ascending numbers: nothing is in step
        with anything, so naming rows individually would list almost the whole
        register and bury every other finding on the screen.
        """
        rows = [
            _row(f"INV-{n:04d}", invoice_date=date(2025, 1, 1) + timedelta(days=60 - n)) for n in range(1, 61)
        ]
        outcome = _fires(_sales(rows), "SEQ-003", 1)
        failure = outcome.failures[0]
        assert "do not follow" in failure.description
        assert "Examples:" in failure.description
        assert failure.evidence_ref == "INV- series"
        assert int(failure.detail["out of order"]) >= 20


class TestDuplicates:
    def test_dup_001_passes_on_unique_invoices(self):
        _clean(_sales([_row("INV-0001"), _row("INV-0002")]), "DUP-001")

    def test_dup_001_catches_a_repeated_number(self):
        outcome = _fires(_sales([_row("INV-0001"), _row("INV-0001")]), "DUP-001", 1)
        assert "is recorded 2 times" in outcome.failures[0].description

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

    def test_dup_004_says_so_with_no_credit_notes(self):
        """A register with no credit notes has had its credit notes checked
        exactly as much as a register with none has credit notes."""
        outcome = _outcome(_sales([_row()]), "DUP-004")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "credit notes" in outcome.skipped_reason.lower()


class TestCutOff:
    def test_cut_002_passes_inside_the_period(self):
        _clean(_both([_row()], [_row("PI-1")]), "CUT-002")

    def test_cut_002_catches_a_line_after_the_period_end(self):
        late = _row(invoice_date=date(2025, 4, 15))
        outcome = _fires(_both([late], [_row("PI-1")]), "CUT-002", 1)
        assert "falls after this return period ends" in outcome.failures[0].description

    def test_cut_005_requires_an_invoice_behind_a_claim(self):
        _clean(_purchases([_row("PI-1")]), "CUT-005")

    def test_cut_005_catches_input_vat_with_no_invoice(self):
        outcome = _fires(_purchases([_row(None)]), "CUT-005", 1)
        assert "no supplier invoice number" in outcome.failures[0].description


class TestWhatTheDescriptionSays:
    """Two rules were blind because they read only the columns.

    The register a real taxpayer sends keys on its own voucher numbers and puts
    the supplier's invoice reference, and the period the charge is for, in the
    narrative. A rule reading the date column alone passes a bill raised in
    April for March; a rule reading the number column alone passes a line whose
    description says "invoice #-".
    """

    def test_cut_005_catches_an_invoice_reference_announced_and_not_given(self):
        rows = [_row("VCH-001", description="Payment against invoice # for security services")]
        outcome = _fires(_purchases(rows), "CUT-005", 1)
        assert "without giving its number" in outcome.failures[0].description

    def test_cut_005_still_passes_a_line_that_gives_one(self):
        rows = [_row("VCH-001", description="Payment against invoice #4471")]
        _clean(_purchases(rows), "CUT-005")

    def test_cut_002_catches_a_charge_for_a_period_outside_the_one_audited(self):
        """Dated inside the quarter, described as being for the month before it."""
        rows = [_row("INV-1", invoice_date=date(2025, 1, 8), description="Mobile bill for December 2024")]
        outcome = _fires(_sales(rows), "CUT-002", 1)
        assert "the supply took place in 2024-12" in outcome.failures[0].description
        assert "VAT is due in the period the supply happened" in outcome.failures[0].description

    def test_cut_002_leaves_a_period_inside_the_quarter_alone(self):
        rows = [_row("INV-1", invoice_date=date(2025, 2, 8), description="Mobile bill for January 2025")]
        _clean(_sales(rows), "CUT-002")

    def test_a_month_with_no_year_is_not_guessed_at(self):
        """Which March it means is not in the file, and guessing is how a
        cut-off finding becomes wrong."""
        rows = [_row("INV-1", invoice_date=date(2025, 2, 8), description="Bill for March")]
        _clean(_sales(rows), "CUT-002")

    def test_a_term_spanning_periods_is_counted_not_raised_per_row(self):
        """A twelve-month service invoiced once is a timing question, not an error."""
        rows = [_row("INV-1", description="Hosting renewal for 12 months")]
        outcome = _clean(_sales(rows), "CUT-002")
        assert "spanning_terms" in outcome.metrics
        assert "taken in full" in outcome.metrics["spanning_terms"]

    def test_the_same_reading_works_in_arabic(self):
        """None of this is vocabulary: the structure is the same in any language."""
        rows = [_row("VCH-1", invoice_date=date(2025, 1, 8), description="سداد فاتورة جوال لشهر ديسمبر 2024")]
        outcome = _fires(_sales(rows), "CUT-002", 1)
        assert "the supply took place in 2024-12" in outcome.failures[0].description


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
