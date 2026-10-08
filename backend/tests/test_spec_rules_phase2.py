"""The spec's phase-2 rules: each one passing, each one failing.

Cross-document rules, so each test names exactly which documents the case
holds. That is half of what is under test: a rule with a document missing must
report NOT_RUN and say what is missing, never a pass - a green reconciliation
screen because the trial balance was never uploaded looks identical to one
because the books agree.

The other half is the tolerance. The spec's recon allowance is min(SAR 100,
0.5%), which is a rounding allowance rather than a materiality threshold, so
the edge cases matter: a rule that fires at SAR 100.00 reports rounding as a
finding, and one that stays quiet at SAR 100.01 lets a real difference past.
"""

from datetime import date
from decimal import Decimal

import app.rules.spec_rules  # noqa: F401 - registers every implementation
from app.domain.documents import DocumentKind
from app.investigation.enums import RuleStatus
from tests.spec_fixtures import (
    account,
    bank_line,
    case,
    clean,
    credit_note,
    fires,
    not_run_for,
    row,
    vat_return,
)

SALES = [row()]
PURCHASES = [row("PI-0001")]


class TestReturnRollUp:
    """VAT-MATH-020..023 - the return against what the registers add up to."""

    def test_output_vat_matches_the_sales_register(self):
        clean(case(sales=SALES, returned=vat_return()), "VAT-MATH-020")

    def test_output_vat_under_declared(self):
        outcome = fires(
            case(sales=[row(), row("INV-2")], returned=vat_return()),
            "VAT-MATH-020",
            1,
        )
        assert "under-declared" in outcome.failures[0].description
        assert outcome.failures[0].amount_sar == Decimal("150.00")

    def test_it_says_which_direction_the_error_runs(self):
        """An assessment and a refund are different findings."""
        over = fires(
            case(sales=SALES, returned=vat_return(vats={"standard_rated_sales": Decimal("500.00")})),
            "VAT-MATH-020",
        )
        assert "over-declared" in over.failures[0].description

    def test_input_vat_matches_the_purchase_register(self):
        clean(
            case(
                purchases=PURCHASES,
                returned=vat_return(vats={"standard_rated_purchases": Decimal("150.00")}),
            ),
            "VAT-MATH-021",
        )

    def test_input_vat_over_claimed(self):
        fires(
            case(
                purchases=PURCHASES,
                returned=vat_return(vats={"standard_rated_purchases": Decimal("900.00")}),
            ),
            "VAT-MATH-021",
            1,
        )

    def test_a_line_flagged_non_recoverable_is_not_in_the_claim(self):
        clean(
            case(
                purchases=[row("PI-1"), row("PI-2", recoverable_flag=False)],
                returned=vat_return(vats={"standard_rated_purchases": Decimal("150.00")}),
            ),
            "VAT-MATH-021",
        )

    def test_the_returns_own_arithmetic_holds(self):
        clean(
            case(
                sales=SALES,
                purchases=PURCHASES,
                returned=vat_return(
                    amounts={"net_vat_due": Decimal("0.00")},
                    vats={"standard_rated_purchases": Decimal("150.00")},
                ),
            ),
            "VAT-MATH-022",
        )

    def test_the_returns_own_arithmetic_is_exact(self):
        """One halala out, because the taxpayer added up their own boxes."""
        outcome = fires(
            case(
                sales=SALES,
                purchases=PURCHASES,
                returned=vat_return(
                    amounts={"net_vat_due": Decimal("0.01")},
                    vats={"standard_rated_purchases": Decimal("150.00")},
                ),
            ),
            "VAT-MATH-022",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("0.01")

    def test_prior_period_corrections_are_brought_into_the_computation(self):
        clean(
            case(
                sales=SALES,
                purchases=PURCHASES,
                returned=vat_return(
                    amounts={
                        "net_vat_due": Decimal("50.00"),
                        "previous_period_corrections": Decimal("50.00"),
                    },
                    vats={"standard_rated_purchases": Decimal("150.00")},
                ),
            ),
            "VAT-MATH-022",
        )

    def test_reverse_charge_self_accounts(self):
        clean(
            case(
                sales=[row("RC-1", supply_category="Reverse charge")],
                purchases=[row("RC-1", supply_category="Reverse charge")],
            ),
            "VAT-MATH-023",
        )

    def test_reverse_charge_output_without_the_matching_deduction(self):
        outcome = fires(
            case(
                sales=[row("RC-1", supply_category="Reverse charge")],
                purchases=[row("PI-1")],
            ),
            "VAT-MATH-023",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("150.00")

    def test_a_register_that_labels_no_reverse_charge_line_cannot_be_tested(self):
        """Silence is not evidence that none exist."""
        not_run_for(
            case(sales=SALES, purchases=PURCHASES),
            "VAT-MATH-023",
            "reverse-charge",
            "not evidence",
        )


class TestOutputReconciliation:
    """REC-OUT-001..004."""

    def test_standard_rated_output_reconciles(self):
        clean(case(sales=SALES, returned=vat_return()), "REC-OUT-001")

    def test_standard_rated_output_short_by_more_than_tolerance(self):
        fires(
            case(sales=SALES, returned=vat_return(vats={"standard_rated_sales": Decimal("40.00")})),
            "REC-OUT-001",
            1,
        )

    def test_it_reports_how_much_of_the_register_stated_no_treatment(self):
        outcome = clean(
            case(
                sales=[row(), row("INV-2", supply_category=None, vat_charged=Decimal("0.00"))],
                returned=vat_return(),
            ),
            "REC-OUT-001",
        )
        assert "unlabelled_lines" in outcome.metrics

    def test_zero_rated_sales_reconcile(self):
        clean(
            case(
                sales=[
                    row(
                        supply_category="Zero rated export",
                        vat_charged=Decimal("0.00"),
                        total_incl_vat=Decimal("1000.00"),
                    )
                ],
                returned=vat_return(amounts={"zero_rated_domestic_sales": Decimal("1000.00")}),
            ),
            "REC-OUT-002",
        )

    def test_zero_rated_sales_declared_beyond_what_the_register_shows(self):
        fires(
            case(
                sales=[
                    row(
                        supply_category="Zero rated export",
                        vat_charged=Decimal("0.00"),
                        total_incl_vat=Decimal("1000.00"),
                    )
                ],
                returned=vat_return(amounts={"zero_rated_domestic_sales": Decimal("5000.00")}),
            ),
            "REC-OUT-002",
            1,
        )

    def test_a_return_stating_no_zero_rated_box_is_not_reconciled(self):
        not_run_for(case(sales=SALES, returned=vat_return()), "REC-OUT-002", "zero-rated")

    def test_a_register_labelling_no_treatment_cannot_contradict_the_return(self):
        """The failure this guards against is the largest one the rule could make.

        Summing a treatment nobody labelled gives zero, and comparing a real
        declared figure against zero reports the taxpayer's entire return as an
        over-declaration - a seven-figure finding produced by a missing column.
        """
        not_run_for(
            case(
                sales=[row(supply_category=None)],
                returned=vat_return(amounts={"zero_rated_domestic_sales": Decimal("5000.00")}),
            ),
            "REC-OUT-002",
            "no line",
            "supply category",
        )

    def test_the_same_guard_holds_for_standard_rated_output(self):
        not_run_for(
            case(sales=[row(supply_category=None)], returned=vat_return()),
            "REC-OUT-001",
            "supply category",
        )

    def test_exempt_sales_reconcile(self):
        clean(
            case(
                sales=[
                    row(
                        supply_category="Exempt",
                        vat_charged=Decimal("0.00"),
                        total_incl_vat=Decimal("1000.00"),
                    )
                ],
                returned=vat_return(amounts={"exempt_sales": Decimal("1000.00")}),
            ),
            "REC-OUT-003",
        )

    def test_exempt_sales_declared_beyond_what_the_register_shows(self):
        fires(
            case(
                sales=[
                    row(
                        supply_category="Exempt",
                        vat_charged=Decimal("0.00"),
                        total_incl_vat=Decimal("1000.00"),
                    )
                ],
                returned=vat_return(amounts={"exempt_sales": Decimal("9000.00")}),
            ),
            "REC-OUT-003",
            1,
        )

    def test_credit_notes_have_reduced_the_declared_output(self):
        clean(
            case(
                sales=[row(), row("INV-2"), credit_note()],
                returned=vat_return(vats={"standard_rated_sales": Decimal("150.00")}),
            ),
            "REC-OUT-004",
        )

    def test_a_return_matching_the_gross_means_the_notes_never_landed(self):
        outcome = fires(
            case(
                sales=[row(), row("INV-2"), credit_note()],
                returned=vat_return(vats={"standard_rated_sales": Decimal("300.00")}),
            ),
            "REC-OUT-004",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("150.00")

    def test_a_register_with_no_credit_notes_is_not_a_pass(self):
        """Nothing to net off is not the same as the netting having been checked."""
        not_run_for(case(sales=SALES, returned=vat_return()), "REC-OUT-004", "credit notes")


class TestInputReconciliation:
    """REC-INP-001..004."""

    def test_recoverable_input_reconciles(self):
        clean(
            case(
                purchases=PURCHASES,
                returned=vat_return(vats={"standard_rated_purchases": Decimal("150.00")}),
            ),
            "REC-INP-001",
        )

    def test_recoverable_input_over_claimed(self):
        fires(
            case(
                purchases=PURCHASES,
                returned=vat_return(vats={"standard_rated_purchases": Decimal("2000.00")}),
            ),
            "REC-INP-001",
            1,
        )

    def test_blocked_vat_traced_out_of_the_claim(self):
        clean(
            case(
                purchases=[
                    row(
                        "PI-1",
                        non_recoverable_amount=Decimal("150.00"),
                        recoverable_flag=False,
                    )
                ],
                books=[account("5000", "Entertainment expense", debit=Decimal("1150.00"))],
            ),
            "REC-INP-002",
        )

    def test_blocked_vat_still_left_in_the_claim(self):
        outcome = fires(
            case(
                purchases=[row("PI-1", non_recoverable_amount=Decimal("50.00"))],
                books=[account("5000", "Entertainment expense", debit=Decimal("1100.00"))],
            ),
            "REC-INP-002",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("100.00")

    def test_a_register_marking_nothing_non_recoverable_is_not_a_pass(self):
        not_run_for(
            case(purchases=PURCHASES, books=[account("5000", "Expenses", debit=Decimal("1000.00"))]),
            "REC-INP-002",
            "not evidence",
        )

    def test_the_input_vat_split_accounts_for_what_was_incurred(self):
        clean(
            case(
                purchases=[
                    row("PI-1", vat_charged=Decimal("150.00"), non_recoverable_amount=Decimal("50.00"))
                ]
            ),
            "REC-INP-003",
        )

    def test_an_amount_in_neither_column(self):
        outcome = fires(
            case(
                purchases=[
                    row(
                        "PI-1",
                        vat_charged=Decimal("150.00"),
                        non_recoverable_amount=Decimal("50.00"),
                        recoverable_flag=False,
                    )
                ]
            ),
            "REC-INP-003",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("100.00")

    def test_a_register_without_the_split_column_is_not_a_pass(self):
        not_run_for(case(purchases=PURCHASES), "REC-INP-003", "non-recoverable")

    def test_reverse_charge_on_the_return_traces_to_the_register(self):
        clean(
            case(
                sales=SALES,
                purchases=[row("PI-1", supply_category="Reverse charge import")],
                returned=vat_return(vats={"imports_reverse_charge": Decimal("150.00")}),
            ),
            "REC-INP-004",
        )

    def test_reverse_charge_declared_but_not_deducted_on_the_register(self):
        fires(
            case(
                sales=SALES,
                purchases=[row("PI-1", supply_category="Reverse charge import")],
                returned=vat_return(vats={"imports_reverse_charge": Decimal("900.00")}),
            ),
            "REC-INP-004",
            1,
        )

    def test_reverse_charge_declared_with_nothing_on_the_register_to_trace(self):
        not_run_for(
            case(
                sales=SALES,
                purchases=PURCHASES,
                returned=vat_return(vats={"imports_reverse_charge": Decimal("150.00")}),
            ),
            "REC-INP-004",
            "cannot be traced",
        )

    def test_a_marked_line_with_an_empty_tax_column_states_no_deduction(self):
        """And was read as a deduction of nothing, which made the whole of the
        declared tax look never claimed.

        The register that reads this way is the ordinary one: no supplier
        charges tax on a reverse-charge supply, so a faithful export leaves the
        column blank. A taxpayer who filed their reverse-charge listing as the
        purchase register, or who sent one register carrying both, drew a
        Critical for the entire declared figure having done nothing wrong.
        """
        not_run_for(
            case(
                sales=SALES,
                purchases=[
                    row("PI-1", supply_category="Reverse charge import", vat_charged=None),
                    row("PI-2", supply_category="Reverse charge import", vat_charged=None),
                ],
                returned=vat_return(vats={"imports_reverse_charge": Decimal("900.00")}),
            ),
            "REC-INP-004",
            "states no deduction",
        )

    def test_a_marked_line_that_does_state_tax_is_still_read(self):
        """The guard is about an empty column, not about a population."""
        fires(
            case(
                sales=SALES,
                purchases=[
                    row("PI-1", supply_category="Reverse charge import"),
                    row("PI-2", supply_category="Reverse charge import", vat_charged=None),
                ],
                returned=vat_return(vats={"imports_reverse_charge": Decimal("900.00")}),
            ),
            "REC-INP-004",
            1,
        )


class TestLedgerReconciliation:
    """REC-GL-*, REC-REV-001, REC-EXP-*."""

    def test_output_vat_control_moved_by_what_was_charged(self):
        clean(
            case(sales=SALES, books=[account("2100", "Output VAT", credit=Decimal("150.00"))]),
            "REC-GL-001",
        )

    def test_output_vat_control_out_of_step_with_the_register(self):
        outcome = fires(
            case(sales=SALES, books=[account("2100", "Output VAT", credit=Decimal("900.00"))]),
            "REC-GL-001",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("750.00")

    def test_a_chart_with_no_vat_account_names_what_it_searched_for(self):
        outcome = not_run_for(
            case(sales=SALES, books=[account("4000", "Sales", credit=Decimal("1000.00"))]),
            "REC-GL-001",
            "output vat",
        )
        assert "confirm which account" in outcome.skipped_reason.lower()

    def test_input_vat_control_moved_by_what_was_recovered(self):
        clean(
            case(purchases=PURCHASES, books=[account("1300", "Input VAT", debit=Decimal("150.00"))]),
            "REC-GL-002",
        )

    def test_input_vat_control_out_of_step(self):
        fires(
            case(purchases=PURCHASES, books=[account("1300", "Input VAT", debit=Decimal("5000.00"))]),
            "REC-GL-002",
            1,
        )

    def test_the_vat_payable_balance_decomposes(self):
        clean(
            case(
                returned=vat_return(),
                books=[
                    account("2100", "Output VAT", credit=Decimal("150.00")),
                    account("1300", "Input VAT", debit=Decimal("50.00")),
                    account("2200", "VAT payable", credit=Decimal("100.00")),
                ],
            ),
            "REC-GL-003",
        )

    def test_the_vat_payable_balance_does_not_decompose(self):
        fires(
            case(
                returned=vat_return(),
                books=[
                    account("2100", "Output VAT", credit=Decimal("150.00")),
                    account("1300", "Input VAT", debit=Decimal("50.00")),
                    account("2200", "VAT payable", credit=Decimal("900.00")),
                ],
            ),
            "REC-GL-003",
            1,
        )

    def test_manual_journals_cannot_be_seen_in_a_trial_balance(self):
        """A pass here would assert an absence the document cannot show."""
        not_run_for(
            case(books=[account("2100", "Output VAT", credit=Decimal("150.00"))]),
            "REC-GL-004",
            "journal",
            "general ledger detail",
        )

    def test_revenue_in_the_ledger_is_the_registers_consideration(self):
        clean(
            case(sales=SALES, books=[account("4000", "Sales revenue", credit=Decimal("1000.00"))]),
            "REC-REV-001",
        )

    def test_revenue_covers_every_treatment_not_only_the_taxable_one(self):
        clean(
            case(
                sales=[
                    row(),
                    row(
                        "INV-2",
                        supply_category="Exempt",
                        vat_charged=Decimal("0.00"),
                        total_incl_vat=Decimal("1000.00"),
                    ),
                ],
                books=[account("4000", "Sales revenue", credit=Decimal("2000.00"))],
            ),
            "REC-REV-001",
        )

    def test_revenue_in_the_ledger_exceeds_the_register(self):
        fires(
            case(sales=SALES, books=[account("4000", "Sales revenue", credit=Decimal("9000.00"))]),
            "REC-REV-001",
            1,
        )

    def test_expenditure_carries_the_vat_that_could_not_be_recovered(self):
        clean(
            case(
                purchases=[row("PI-1", non_recoverable_amount=Decimal("150.00"))],
                books=[account("5000", "Purchases expense", debit=Decimal("1150.00"))],
            ),
            "REC-EXP-001",
        )

    def test_expenditure_out_of_step_with_the_register(self):
        fires(
            case(purchases=PURCHASES, books=[account("5000", "Purchases", debit=Decimal("8000.00"))]),
            "REC-EXP-001",
            1,
        )

    def test_recoverable_vat_is_not_also_sitting_in_the_expense(self):
        clean(
            case(purchases=PURCHASES, books=[account("5000", "Purchases", debit=Decimal("1000.00"))]),
            "REC-EXP-002",
        )

    def test_recoverable_vat_double_counted_into_the_expense(self):
        outcome = fires(
            case(purchases=PURCHASES, books=[account("5000", "Purchases", debit=Decimal("1150.00"))]),
            "REC-EXP-002",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("150.00")


class TestBankAgainstSales:
    """BANK-REC-*."""

    def test_deposits_reconcile_to_expected_receipts(self):
        clean(case(sales=SALES, statement=[bank_line()]), "BANK-REC-001")

    def test_an_invoice_still_outstanding_is_not_expected_in_the_bank(self):
        clean(
            case(
                sales=[row(), row("INV-2", payment_status="Unpaid")],
                statement=[bank_line()],
            ),
            "BANK-REC-001",
        )

    def test_deposits_far_beyond_expected_receipts(self):
        fires(case(sales=SALES, statement=[bank_line(deposit_amount=Decimal("50000.00"))]), "BANK-REC-001", 1)

    def test_a_deposit_naming_its_invoice_is_matched(self):
        clean(case(sales=SALES, statement=[bank_line()]), "BANK-REC-002")

    def test_a_deposit_matching_on_amount_and_date_is_matched(self):
        clean(case(sales=SALES, statement=[bank_line(description="Transfer")]), "BANK-REC-002")

    def test_a_deposit_that_ties_to_nothing(self):
        fires(
            case(
                sales=SALES,
                statement=[bank_line(description="Cash", deposit_amount=Decimal("7777.00"))],
            ),
            "BANK-REC-002",
            1,
        )

    def test_an_unmatched_deposit_is_stated_as_a_question_not_a_verdict(self):
        outcome = fires(
            case(
                sales=SALES,
                statement=[bank_line(description="Cash", deposit_amount=Decimal("7777.00"))],
            ),
            "BANK-REC-002",
        )
        assert "not that the receipt is undeclared" in outcome.metrics["note"]

    def test_a_small_unexplained_deposit_is_below_materiality(self):
        clean(
            case(
                sales=SALES,
                statement=[bank_line(description="Cash", deposit_amount=Decimal("50.00"))],
            ),
            "BANK-REC-003",
        )

    def test_a_material_unexplained_deposit_is_critical(self):
        outcome = fires(
            case(
                sales=SALES,
                statement=[bank_line(description="Cash", deposit_amount=Decimal("500000.00"))],
            ),
            "BANK-REC-003",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("500000.00")

    def test_a_narration_naming_a_loan_explains_a_material_deposit(self):
        clean(
            case(
                sales=SALES,
                statement=[
                    bank_line(
                        description="Loan drawdown - Bank facility", deposit_amount=Decimal("500000.00")
                    )
                ],
            ),
            "BANK-REC-003",
        )

    def test_a_card_settlement_inside_the_window(self):
        clean(
            case(
                sales=SALES,
                statement=[bank_line(description="MADA settlement", transaction_date=date(2025, 1, 17))],
            ),
            "BANK-REC-004",
        )

    def test_a_card_settlement_beyond_the_window(self):
        fires(
            case(
                sales=SALES,
                statement=[bank_line(description="MADA settlement", transaction_date=date(2025, 3, 1))],
            ),
            "BANK-REC-004",
            1,
        )

    def test_a_statement_labelling_no_card_settlement_cannot_be_tested(self):
        not_run_for(case(sales=SALES, statement=[bank_line()]), "BANK-REC-004", "card settlement")

    def test_an_unpaid_invoice_with_a_matching_receipt_is_fine(self):
        clean(
            case(sales=[row(payment_status="Unpaid")], statement=[bank_line()]),
            "BANK-REC-010",
        )

    def test_an_unpaid_invoice_with_no_receipt_at_all(self):
        fires(
            case(
                sales=[row(payment_status="Unpaid")],
                statement=[bank_line(description="Other", deposit_amount=Decimal("25.00"))],
            ),
            "BANK-REC-010",
            1,
        )

    def test_a_register_without_a_payment_status_cannot_answer_this(self):
        not_run_for(case(sales=SALES, statement=[bank_line()]), "BANK-REC-010", "payment status")

    def test_a_deposit_explained_by_its_narration(self):
        clean(
            case(
                sales=SALES,
                statement=[
                    bank_line(),
                    bank_line(description="Transfer from own account", deposit_amount=Decimal("9000.00")),
                ],
            ),
            "BANK-REC-011",
        )

    def test_a_deposit_explained_by_nothing_at_all(self):
        fires(
            case(
                sales=SALES,
                statement=[bank_line(description="", deposit_amount=Decimal("9000.00"))],
            ),
            "BANK-REC-011",
            1,
        )

    def test_refunds_paid_match_the_credit_notes_issued(self):
        clean(
            case(
                sales=[row(), credit_note()],
                statement=[
                    bank_line(
                        description="Refund to customer",
                        deposit_amount=None,
                        withdrawal_amount=Decimal("1150.00"),
                    )
                ],
            ),
            "BANK-REC-012",
        )

    def test_a_credit_note_where_no_money_ever_left(self):
        outcome = fires(
            case(sales=[row(), credit_note()], statement=[bank_line()]),
            "BANK-REC-012",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("1150.00")


class TestBankAgainstLedger:
    """BANK-GL-*."""

    def test_the_cash_book_agrees_with_the_bank(self):
        clean(
            case(
                statement=[bank_line(running_balance=Decimal("1150.00"))],
                books=[account("1000", "Bank - current account", debit=Decimal("1150.00"))],
            ),
            "BANK-GL-001",
        )

    def test_the_cash_book_and_the_bank_disagree(self):
        outcome = fires(
            case(
                statement=[bank_line(running_balance=Decimal("1150.00"))],
                books=[account("1000", "Bank - current account", debit=Decimal("2000.00"))],
            ),
            "BANK-GL-001",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("850.00")

    def test_a_statement_with_no_running_balance_cannot_be_reconciled(self):
        not_run_for(
            case(
                statement=[bank_line(running_balance=None)],
                books=[account("1000", "Bank", debit=Decimal("1150.00"))],
            ),
            "BANK-GL-001",
            "running balance",
        )

    def test_aged_reconciling_items_need_the_working_paper(self):
        not_run_for(
            case(statement=[bank_line()], books=[account("1000", "Bank", debit=Decimal("1150.00"))]),
            "BANK-GL-002",
            "working paper",
        )

    def test_bank_charges_recorded_in_the_ledger(self):
        clean(
            case(
                statement=[
                    bank_line(
                        description="Bank charges",
                        deposit_amount=None,
                        withdrawal_amount=Decimal("25.00"),
                    )
                ],
                books=[account("6100", "Bank charges", debit=Decimal("25.00"))],
            ),
            "BANK-GL-003",
        )

    def test_bank_charges_with_nowhere_in_the_ledger_to_have_gone(self):
        outcome = fires(
            case(
                statement=[
                    bank_line(
                        description="Service charge",
                        deposit_amount=None,
                        withdrawal_amount=Decimal("25.00"),
                    )
                ],
                books=[account("4000", "Sales", credit=Decimal("1000.00"))],
            ),
            "BANK-GL-003",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("25.00")

    def test_a_statement_with_no_charges_passes(self):
        clean(
            case(statement=[bank_line()], books=[account("4000", "Sales", credit=Decimal("1000.00"))]),
            "BANK-GL-003",
        )


class TestCreditNotes:
    """CN-001..003."""

    def test_a_note_pointing_at_an_invoice_that_is_there(self):
        clean(case(sales=[row(), credit_note()]), "CN-001")

    def test_a_note_pointing_at_an_invoice_that_is_not(self):
        outcome = fires(case(sales=[row(), credit_note(against="INV-9999")]), "CN-001", 1)
        assert "earlier period" in outcome.failures[0].description

    def test_notes_within_the_invoice_they_reduce(self):
        clean(case(sales=[row(), credit_note(total_incl_vat=Decimal("-500.00"))]), "CN-002")

    def test_two_partial_notes_that_together_exceed_the_invoice(self):
        """Each is smaller than the invoice; the pair is not."""
        outcome = fires(
            case(
                sales=[
                    row(),
                    credit_note("CN-1", total_incl_vat=Decimal("-800.00")),
                    credit_note("CN-2", total_incl_vat=Decimal("-800.00")),
                ]
            ),
            "CN-002",
            1,
        )
        assert outcome.failures[0].amount_sar == Decimal("450.00")

    def test_a_note_inside_the_return_period(self):
        clean(case(sales=[row(), credit_note()], returned=vat_return()), "CN-003")

    def test_a_note_dated_outside_the_period_it_is_taken_in(self):
        fires(
            case(
                sales=[row(), credit_note(invoice_date=date(2024, 11, 5))],
                returned=vat_return(),
            ),
            "CN-003",
            1,
        )


class TestCutOffAndCrossPeriod:
    """CUT-001, CUT-004, DUP-003."""

    def test_invoices_inside_the_return_period(self):
        clean(case(sales=SALES, returned=vat_return()), "CUT-001")

    def test_an_invoice_after_the_period_end(self):
        outcome = fires(
            case(sales=[row(invoice_date=date(2025, 4, 10))], returned=vat_return()),
            "CUT-001",
            1,
        )
        assert "after" in outcome.failures[0].description

    def test_an_invoice_before_the_period_start(self):
        fires(
            case(sales=[row(invoice_date=date(2024, 12, 20))], returned=vat_return()),
            "CUT-001",
            1,
        )

    def test_a_prior_period_invoice_paid_in_this_one_is_justified(self):
        clean(
            case(
                sales=[row(invoice_date=date(2024, 12, 20), payment_status="Paid")],
                returned=vat_return(),
            ),
            "CUT-004",
        )

    def test_a_prior_period_invoice_with_no_justification(self):
        fires(
            case(
                sales=[row(invoice_date=date(2024, 12, 20), payment_status="Unpaid")],
                returned=vat_return(),
            ),
            "CUT-004",
            1,
        )

    def test_prior_period_invoices_with_no_payment_column_cannot_be_judged(self):
        not_run_for(
            case(sales=[row(invoice_date=date(2024, 12, 20))], returned=vat_return()),
            "CUT-004",
            "payment status",
        )

    def test_a_cross_period_duplicate_needs_the_prior_period(self):
        outcome = not_run_for(
            case(purchases=PURCHASES, returned=vat_return()),
            "DUP-003",
            "earlier period",
            "prior period's purchase register",
        )
        assert outcome.status is RuleStatus.NOT_RUN


class TestNothingPassesWithoutTheDocuments:
    """The property the whole engine turns on."""

    def test_every_phase_two_rule_reports_not_run_or_pending_on_an_empty_case(self):
        from app.rules.engine import run
        from app.rules.rulebook import Phase

        result = run(case(), phase=Phase.CROSS_DOCUMENT)
        assert not [o for o in result.outcomes if o.status is RuleStatus.PASSED]
        assert not [o for o in result.outcomes if o.status is RuleStatus.EXCEPTION]

    def test_a_reconciliation_with_no_return_is_pending_rather_than_passing(self):
        """Two ways a rule declines to answer, and neither may look like a pass.

        Gated before it runs, it is pending and names the return as what would
        unblock it. Run with a document its implementation needs, it reports
        NOT_RUN and says which. The one thing that must never happen is a green
        reconciliation against a return nobody uploaded.
        """
        from app.rules.engine import run

        for rule_id in ("VAT-MATH-020", "REC-OUT-001", "REC-INP-001", "CUT-001"):
            result = run(case(sales=SALES, purchases=PURCHASES, returned=None), only=[rule_id])
            for outcome in result.outcomes:
                assert outcome.status is RuleStatus.NOT_RUN, rule_id
                assert "return" in outcome.skipped_reason.lower(), rule_id
            for waiting in result.pending:
                assert DocumentKind.VAT_RETURN in waiting.waiting_for, rule_id

    def test_a_pending_rule_names_what_would_unblock_it(self):
        from app.rules.engine import run

        result = run(case(sales=SALES), only=["REC-OUT-001"])
        assert not result.outcomes
        assert result.pending[0].needs_all is True
        assert [k.value for k in result.pending[0].waiting_for] == ["VAT_RETURN"]
