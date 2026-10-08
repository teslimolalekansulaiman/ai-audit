"""What the file gave us to check, and what testing it without a treatment column means.

Two changes are under test here, and both exist because a real register arrived
carrying nine of its fourteen canonical fields and the screen reported seven
checks with no indication that the other fifty-six had nothing to look at.

The first is the coverage report: every field the canonical schema declares for
a document type, placed in a state by counting, so a pass is read against the
population it actually covered.

The second is what a rate rule does when the file states no treatment. It used
to test nothing. It now tests the arithmetic against the rates the law leaves
open, which is a weaker claim than checking a stated treatment and a much
stronger one than silence.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.coverage import FieldState, coverage
from app.rules.engine import not_run
from app.rules.registry import RegisterView

from .spec_fixtures import case, clean, context, fires, outcome_of, row


def purchase_view(rows, *, missing=()) -> RegisterView:
    return RegisterView(
        dataset_id=None,
        kind=DatasetKind.PURCHASE_REGISTER,
        rows=list(rows),
        missing_fields=list(missing),
    )


def covered(view: RegisterView, outcomes=None):
    ctx = context(**{DatasetKind.PURCHASE_REGISTER: view})
    found = coverage(ctx, [DocumentKind.PURCHASE_REGISTER], outcomes)
    assert len(found) == 1
    return found[0]


def state_of(document, name: str) -> FieldState:
    return next(f.state for f in document.fields if f.name == name)


class TestWhatTheFileSupplied:
    def test_a_field_stated_on_every_row_is_complete(self):
        document = covered(purchase_view([row(), row("INV-0002")]))
        assert state_of(document, "net_consideration") is FieldState.COMPLETE

    def test_a_field_stated_on_some_rows_is_partial_and_counts_both(self):
        document = covered(purchase_view([row(), row("INV-0002", description=None)]))
        entry = next(f for f in document.fields if f.name == "description")
        assert entry.state is FieldState.PARTIAL
        assert (entry.populated, entry.rows) == (1, 2)
        assert "1 of 2" in entry.statement()

    def test_a_column_nothing_could_bind_to_is_absent(self):
        document = covered(purchase_view([row()], missing=["vendor_vatin"]))
        assert state_of(document, "vendor_vatin") is FieldState.ABSENT

    def test_a_bound_column_holding_nothing_is_empty_not_absent(self):
        """Different facts, and an auditor asking why needs to know which.

        Absent is a file that omits the column. Empty is a system that exports
        it and never fills it in, which is a statement about the taxpayer.
        """
        # The row carries the storage name; the schema reports the field name.
        document = covered(
            purchase_view([row(counterparty_tax_id=None), row("INV-0002", counterparty_tax_id=None)])
        )
        assert state_of(document, "vendor_vatin") is FieldState.EMPTY

    def test_a_field_no_spreadsheet_could_carry_says_so(self):
        """A QR code lives in the e-invoice, not in an export of one."""
        sales = RegisterView(dataset_id=None, kind=DatasetKind.SALES_REGISTER, rows=[row()])
        ctx = context(**{DatasetKind.SALES_REGISTER: sales})
        document = coverage(ctx, [DocumentKind.SALES_REGISTER])[0]
        unavailable = [f for f in document.fields if f.state is FieldState.NOT_IN_REGISTER]
        assert unavailable, "the sales schema declares fields a register cannot carry"
        assert all("e-invoice" in f.statement() for f in unavailable)

    def test_the_headline_counts_what_was_supplied_against_what_was_declared(self):
        document = covered(purchase_view([row()], missing=["gl_account", "vat_rate"]))
        assert f"{len(document.carried)} of {len(document.fields)}" in document.headline()

    def test_a_column_that_is_empty_counts_as_missing_alongside_one_that_is_absent(self):
        """Both gave the rules nothing. The states say which, the list says how many."""
        document = covered(purchase_view([row(description=None)], missing=["vendor_vatin"]))
        states = {f.name: f.state for f in document.missing}
        assert states["vendor_vatin"] is FieldState.ABSENT
        assert states["description"] is FieldState.EMPTY

    def test_gaps_are_listed_before_the_fields_that_were_fine(self):
        """The part an auditor can act on does not go under nine that were fine.

        Read off the ordering the list promises - required before optional, then
        by name - rather than off which gap happens to sort first: the schema
        grows optional fields, and a fixture leaving them blank is not a file
        whose one gap moved down the list."""
        document = covered(purchase_view([row()], missing=["gl_account"]))
        gaps = document.missing

        assert "gl_account" in [gap.name for gap in gaps]
        assert not {gap.name for gap in gaps} & {field.name for field in document.carried}
        assert list(gaps) == sorted(gaps, key=lambda gap: (not gap.required, gap.name))

    def test_an_absence_carries_the_checks_it_cost(self):
        outcomes = {"VAT-MATH-013": not_run("no split stated", "non_recoverable_amount")}
        document = covered(purchase_view([row()], missing=["non_recoverable_amount"]), outcomes)
        entry = next(f for f in document.fields if f.name == "non_recoverable_amount")
        assert entry.costs == ("VAT-MATH-013",)

    def test_a_field_that_is_present_carries_no_cost_even_if_a_rule_named_it(self):
        """A rule declining for another reason must not accuse a healthy column."""
        outcomes = {"DATA-002": not_run("nothing to read", "description")}
        document = covered(purchase_view([row(description="A supply")]), outcomes)
        entry = next(f for f in document.fields if f.name == "description")
        assert entry.costs == ()

    def test_a_document_with_no_row_schema_is_omitted_rather_than_reported_empty(self):
        """A VAT return is boxes, not rows. An empty table would read as a gap."""
        assert coverage(context(), [DocumentKind.VAT_RETURN]) == []

    def test_the_report_is_driven_by_the_schema_not_by_the_rows(self):
        """Every declared field appears, including the ones this file never had."""
        from app.ingest.canonical import schema_for

        document = covered(purchase_view([row()]))
        assert {f.name for f in document.fields} == {
            f.name for f in schema_for(DocumentKind.PURCHASE_REGISTER)
        }


class TestRateWithoutAStatedTreatment:
    """What VAT-MATH-010 does with a register that never says how a supply was treated."""

    def test_a_line_at_the_standard_rate_passes_without_a_category(self):
        ctx = case(purchases=[row(supply_category=None, vat_rate=None)])
        clean(ctx, "VAT-MATH-010")

    def test_a_line_carrying_no_vat_passes_without_a_category(self):
        """Zero rated, exempt and out of scope all produce nil. Any of them is lawful."""
        ctx = case(
            purchases=[
                row(
                    supply_category=None,
                    vat_rate=None,
                    vat_charged=Decimal("0.00"),
                    total_incl_vat=Decimal("1000.00"),
                    implied_vat_rate=Decimal("0"),
                )
            ]
        )
        clean(ctx, "VAT-MATH-010")

    def test_a_rate_the_law_does_not_allow_is_reported(self):
        ctx = case(
            purchases=[
                row(
                    supply_category=None,
                    vat_rate=None,
                    vat_charged=Decimal("75.00"),
                    total_incl_vat=Decimal("1075.00"),
                    implied_vat_rate=Decimal("0.075"),
                )
            ]
        )
        outcome = fires(ctx, "VAT-MATH-010", 1)
        assert outcome.failures[0].detail["basis"] == "derived"

    def test_the_finding_does_not_assert_which_treatment_was_owed(self):
        """One row aggregating two supplies gives the same arithmetic as an error.

        So the sentence says the question is open. Claiming the shortfall as tax
        would be the engine deciding something only evidence can.
        """
        ctx = case(
            purchases=[
                row(
                    supply_category=None,
                    vat_rate=None,
                    vat_charged=Decimal("75.00"),
                    total_incl_vat=Decimal("1075.00"),
                    implied_vat_rate=Decimal("0.075"),
                )
            ]
        )
        description = fires(ctx, "VAT-MATH-010").failures[0].description
        assert "nothing in the file says which it should have been" in description
        assert "does not say how this supply was treated" in description

    def test_a_stated_treatment_is_still_tested_against_that_treatment(self):
        ctx = case(purchases=[row(vat_charged=Decimal("120.00"), total_incl_vat=Decimal("1120.00"))])
        outcome = fires(ctx, "VAT-MATH-010", 1)
        assert outcome.failures[0].detail["basis"] == "stated"

    def test_a_line_labelled_something_else_is_left_to_its_own_rule(self):
        ctx = case(
            purchases=[
                row(
                    supply_category="Zero-rated",
                    vat_rate=Decimal("0"),
                    vat_charged=Decimal("0.00"),
                    total_incl_vat=Decimal("1000.00"),
                )
            ]
        )
        assert outcome_of(ctx, "VAT-MATH-010").status is RuleStatus.NOT_RUN

    def test_the_metrics_say_which_basis_each_line_was_tested_on(self):
        ctx = case(
            purchases=[
                row(),
                row("INV-0002", supply_category=None, vat_rate=None),
            ]
        )
        metrics = outcome_of(ctx, "VAT-MATH-010").metrics
        assert "1 line(s) tested against the treatment they state" in metrics["stated_treatment"]
        assert "1 line(s) state no treatment" in metrics["derived_treatment"]

    def test_a_line_with_no_amounts_is_reported_as_untested_not_passed(self):
        ctx = case(
            purchases=[
                row(
                    supply_category=None,
                    vat_rate=None,
                    amount_excl_vat=None,
                    vat_charged=None,
                    implied_vat_rate=None,
                )
            ]
        )
        outcome = outcome_of(ctx, "VAT-MATH-010")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "no rate could be tested" in (outcome.skipped_reason or "")


class TestTheRuleThatCannotAnswerWithoutATreatment:
    def test_data_013_declines_and_names_the_field_that_stopped_it(self):
        """It asks whether the rate agrees with the treatment. No treatment, no question."""
        ctx = case(purchases=[row(supply_category=None, vat_rate=None)])
        outcome = outcome_of(ctx, "DATA-013")
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.blocked_fields == ("supply_category",)

    def test_it_points_at_the_rules_that_did_test_those_lines(self):
        """A decline that leaves the auditor thinking nothing was checked is misleading."""
        ctx = case(purchases=[row(supply_category=None, vat_rate=None)])
        assert "law allows" in (outcome_of(ctx, "DATA-013").skipped_reason or "")


class TestTheAuditPeriod:
    """The period is the case's, and a rule that needs one gets it from there.

    Reading it off the VAT return meant a case holding a register and no return
    had no period at all, and every cut-off rule declined on data that could
    have answered it - on a case whose period had been known since it opened.
    """

    @staticmethod
    def _resolve(case, vat_return):
        import asyncio

        from app.investigation.orchestrator import _audit_period

        class Session:
            async def get(self, _model, _id):
                return case

        return asyncio.run(_audit_period(Session(), uuid.uuid4(), vat_return))

    def test_it_comes_from_the_case_when_no_return_is_attached(self):
        opened = SimpleNamespace(tax_period_from=date(2025, 4, 1), tax_period_to=date(2025, 6, 30))
        assert self._resolve(opened, None) == (date(2025, 4, 1), date(2025, 6, 30))

    def test_the_case_is_the_authority_even_when_a_return_states_its_own(self):
        """A return covering a different span is a finding, not a redefinition."""
        opened = SimpleNamespace(tax_period_from=date(2025, 4, 1), tax_period_to=date(2025, 6, 30))
        declared = SimpleNamespace(period_from=date(2025, 1, 1), period_to=date(2025, 3, 31))
        assert self._resolve(opened, declared) == (date(2025, 4, 1), date(2025, 6, 30))

    def test_it_falls_back_to_the_return_when_the_case_is_gone(self):
        declared = SimpleNamespace(period_from=date(2025, 1, 1), period_to=date(2025, 3, 31))
        assert self._resolve(None, declared) == (date(2025, 1, 1), date(2025, 3, 31))

    def test_a_cut_off_rule_runs_on_a_register_with_no_return(self):
        """The behaviour the plumbing exists for: CUT-002 had been declining here."""
        ctx = case(purchases=[row()], period=(date(2025, 1, 1), date(2025, 3, 31)))
        assert outcome_of(ctx, "CUT-002").status is not RuleStatus.NOT_RUN


class TestNeutrality:
    """The new code is as blind to the file as the rest of the engine."""

    def test_the_lawful_rates_come_from_the_spec_not_from_a_literal(self):
        from app.rules.rulebook import standard_rate
        from app.rules.spec_rules.support import lawful_rates

        assert standard_rate() in lawful_rates(standard_rate())

    def test_coverage_takes_every_field_name_from_the_schema(self):
        """It never names a column itself, so a file it has never seen reads the same.

        The failure this prevents is the obvious one: a report that knows about
        `supply_category` because somebody typed it here would silently omit a
        field the schema gained later, and quietly mis-describe a document type
        it was never updated for.
        """
        import ast
        import inspect

        from app.ingest.canonical import schema_for
        from app.rules import coverage as module

        declared = {field.name for kind in DocumentKind for field in schema_for(kind)} | {
            field.column for kind in DocumentKind for field in schema_for(kind)
        }
        literals = {
            node.value
            for node in ast.walk(ast.parse(inspect.getsource(module)))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        assert not (literals & declared), literals & declared

    def test_it_reads_rows_by_name_and_never_by_position(self):
        import ast
        import inspect

        from app.rules import coverage as module

        subscripts = [
            node
            for node in ast.walk(ast.parse(inspect.getsource(module)))
            if isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)
        ]
        assert not subscripts, "a row read by column position is a row read from one file"

    def test_a_register_in_any_language_is_described_identically(self):
        """State comes from counting, so the words in the cells cannot change it."""
        english = covered(purchase_view([row(description="Consulting services")]))
        arabic = covered(purchase_view([row(description="خدمات استشارية")]))
        assert [f.state for f in english.fields] == [f.state for f in arabic.fields]

    def test_every_rule_still_has_an_implementation(self):
        """The rate change touched a shared helper; the registry must still agree."""
        from app.rules.rulebook import coverage as rule_coverage

        found = rule_coverage()
        assert found.aligned, found.describe()


class TestAFieldTheRowsDoNotCarry:
    """A canonical field the rules read in another shape than one column per row.

    A bank statement's direction is deposit and withdrawal amounts, and its
    opening and closing balances belong to the statement rather than to any one
    line. Counting zero values on those and reporting the column empty would be
    a confident claim about the taxpayer's file drawn from a detail of our own
    plumbing - the exact kind of false certainty this report exists to remove.
    """

    @staticmethod
    def _statement():
        from datetime import date as _date

        from app.rules.registry import BankLineView, BankView

        line = BankLineView(
            row_id=None,
            row_number=2,
            transaction_date=_date(2025, 1, 5),
            description="Transfer",
            counterparty_ref=None,
            deposit_amount=Decimal("100.00"),
            withdrawal_amount=None,
            running_balance=Decimal("100.00"),
        )
        ctx = context(**{DatasetKind.BANK_STATEMENT: BankView(dataset_id=None, lines=[line])})
        return coverage(ctx, [DocumentKind.BANK_STATEMENT])[0]

    def test_it_is_not_reported_as_an_empty_column(self):
        assert state_of(self._statement(), "direction") is not FieldState.EMPTY

    def test_it_says_the_rules_read_it_another_way(self):
        entry = next(f for f in self._statement().fields if f.name == "direction")
        assert entry.state is FieldState.SUPPLIED
        assert "another shape" in entry.statement()

    def test_it_does_not_count_against_what_the_file_supplied(self):
        """The file did supply it. Only this report cannot count it."""
        document = self._statement()
        assert "direction" not in {f.name for f in document.missing}

    def test_a_field_the_rows_do_carry_is_still_counted(self):
        assert state_of(self._statement(), "transaction_date") is FieldState.COMPLETE

    def test_every_view_is_checked_against_its_schema(self):
        """The failure this class was written for, stated once for every type.

        A canonical field whose name does not match the attribute a rule reads
        would be silently reported as an empty column on every file forever.
        """
        from app.ingest.canonical import schema_for
        from app.rules.coverage import _SOURCES
        from app.rules.registry import BankLineView, CustomsLineView, LedgerAccountView, RowView

        views = {
            DocumentKind.SALES_REGISTER: RowView,
            DocumentKind.PURCHASE_REGISTER: RowView,
            DocumentKind.BANK_STATEMENT: BankLineView,
            DocumentKind.TRIAL_BALANCE: LedgerAccountView,
            DocumentKind.CUSTOMS_IMPORT: CustomsLineView,
            DocumentKind.CUSTOMS_EXPORT: CustomsLineView,
            DocumentKind.TAXPAYER_IMPORTS: RowView,
            DocumentKind.TAXPAYER_EXPORTS: RowView,
            DocumentKind.EXEMPT_PURCHASES: RowView,
            DocumentKind.REVERSE_CHARGE_PURCHASES: RowView,
        }
        assert set(views) == set(_SOURCES), "a document type gained a source without a view here"
        unreadable = {
            kind: sorted(
                f.name for f in schema_for(kind) if f.mappable and f.column not in view.__annotations__
            )
            for kind, view in views.items()
        }
        # Every entry here is a deliberate one: the fact exists but not as one
        # attribute per row. Anything new appearing means a field was added
        # without deciding how this report should describe it.
        #
        # The trial balance's four are the single-column forms of the three
        # tiers, plus the Dr/Cr marker that separates one of them. The parser
        # converts each into the debit and credit columns the rules read, so
        # the fact a file wrote in one column reaches a rule in two - which is
        # the same thing the bank statement's three do, and which the report
        # already has a word for.
        assert unreadable == {
            DocumentKind.SALES_REGISTER: [],
            DocumentKind.PURCHASE_REGISTER: [],
            DocumentKind.BANK_STATEMENT: ["closing_balance", "direction", "opening_balance"],
            DocumentKind.TRIAL_BALANCE: [
                "closing_balance",
                "movement_direction",
                "opening_balance",
                "period_movement",
            ],
            DocumentKind.CUSTOMS_IMPORT: [],
            DocumentKind.CUSTOMS_EXPORT: [],
            DocumentKind.TAXPAYER_IMPORTS: [],
            DocumentKind.TAXPAYER_EXPORTS: [],
            DocumentKind.EXEMPT_PURCHASES: [],
            DocumentKind.REVERSE_CHARGE_PURCHASES: [],
        }, unreadable
