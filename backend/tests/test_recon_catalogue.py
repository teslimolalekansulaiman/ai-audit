"""Which reconciliations a case can support, and what each one concluded.

The failure this guards against is not a wrong number. It is a screen that
reports SAR 4m unexplained when the truth is that the two sides never measured
the same thing - a bank's whole credit side against declared sales, customs
exports against a zero-rated box that also holds services. A residual computed
across an incomparability is not a finding that turned out to be wrong; it is a
finding about nothing, and an auditor who chases two of them stops reading the
screen.

So most of what is tested here is the refusal to compute. Three gates in order:
is the evidence on the case, can the two populations be compared at all, and
only then what do the figures say. And the three kinds of obstacle stay apart,
because they ask three different things of the auditor - an upload, a
confirmation, or nothing at all.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation.enums import (
    ReconciliationAvailability,
    ReconciliationKind,
    ReconciliationStatus,
)
from app.rules.recon_catalogue import CATALOGUE, Blocker, spec_for
from app.rules.recon_runner import builder_for, run, unlocks

from .spec_fixtures import account, case, ledger, row, vat_return

D = Decimal


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


def _filed(**amounts):
    """A return that states its totals, so a comparison has two sides.

    The bare fixture states the standard-rated box and not the total, which
    makes the sales bridge decline for want of a side. That is correct and it
    is not what most of these tests are about.
    """
    return vat_return(amounts={"total_sales": D("1000.00"), **amounts})


class TestTheCatalogueIsWhole:
    def test_every_kind_has_a_specification(self):
        """A kind with no entry reaches an auditor as a bare identifier with no
        interpretation, which is the one thing the catalogue exists to stop."""
        missing = [k.value for k in ReconciliationKind if spec_for(k) is None]
        assert not missing, missing

    def test_every_entry_says_what_it_means_and_what_it_does_not_prove(self):
        for spec in CATALOGUE:
            assert spec.why, spec.kind
            assert spec.means, spec.kind
            assert spec.title, spec.kind

    def test_every_entry_that_runs_says_what_explains_a_difference(self):
        """Read before a residual is treated as anything. Most differences on
        most cases are one of these, and a screen that omits them invites an
        auditor to treat the first number they see as an exposure."""
        for spec in CATALOGUE:
            if spec.availability is ReconciliationAvailability.FUTURE:
                continue
            assert spec.explains, f"{spec.kind.value} names nothing that could explain a difference"
            assert spec.next_step, spec.kind

    def test_a_capability_blocker_never_asks_the_taxpayer_for_anything(self):
        """The guide is explicit: if evidence exists and the analysis cannot be
        performed, that is not a document request. A letter sent because the
        engine is short of a feature arrives as a question nobody can answer."""
        for spec in CATALOGUE:
            for condition in spec.needs:
                if condition.blocker is Blocker.CAPABILITY:
                    assert condition.says, condition.key


class TestOnlyWhatTheCaseSupports:
    """The catalogue is wide; what runs is narrow, and the gap is the point."""

    def test_a_case_with_nothing_on_it_runs_nothing_and_blames_no_taxpayer(self):
        results = run(case())
        assert all(r.status is ReconciliationStatus.NOT_RUN for r in results)
        assert all(not r.ran for r in results)

    def test_a_return_and_a_sales_register_draw_the_sales_comparisons(self):
        results = run(case(sales=[row("SI-1")], returned=_filed()))
        assert _result(results, ReconciliationKind.SALES).ran
        assert _result(results, ReconciliationKind.OUTPUT_VAT).ran

    def test_and_do_not_draw_the_purchase_ones(self):
        results = run(case(sales=[row("SI-1")], returned=_filed()))
        purchase = _result(results, ReconciliationKind.PURCHASE)
        assert purchase.status is ReconciliationStatus.NOT_RUN
        assert purchase.blocked is not None
        assert purchase.blocked.blocker is Blocker.EVIDENCE

    def test_the_missing_document_is_named_so_it_can_be_asked_for(self):
        results = run(case(sales=[row("SI-1")], returned=_filed()))
        purchase = _result(results, ReconciliationKind.PURCHASE)
        assert DocumentKind.PURCHASE_REGISTER in purchase.blocked.documents
        assert purchase.blocked.can_be_requested

    def test_what_one_more_upload_would_buy_is_the_useful_answer(self):
        """Not 'eight comparisons did not run' but 'the purchase register buys
        you three of them'. On a thin case this is the next action."""
        results = run(case(sales=[row("SI-1")], returned=_filed()))
        by_document = unlocks(results)
        assert DocumentKind.PURCHASE_REGISTER in by_document
        assert len(by_document[DocumentKind.PURCHASE_REGISTER]) >= 3

    def test_a_comparison_with_no_implementation_says_so_rather_than_vanishing(self):
        """Declared and unbuilt is an honest statement of coverage. Quietly
        absent is a claim nobody can check."""
        unbuilt = [k for k in ReconciliationKind if builder_for(k) is None]
        assert unbuilt, "this test is meaningless once everything is built"
        for kind in unbuilt:
            assert spec_for(kind) is not None


class TestTheHarderGate:
    """Evidence present, and the comparison still must not be drawn."""

    def test_bank_against_sales_is_not_comparable_until_receipts_are_classified(self):
        """The single commonest way to manufacture a finding from nothing: the
        credit side holds loans, transfers and owner funding, and only the
        customer receipts are consideration for a supply."""
        results = run(case(sales=[row("SI-1")], statement=[], returned=_filed()))
        bank = _result(results, ReconciliationKind.BANK_RECEIPTS_VS_SALES)
        assert bank.status is not ReconciliationStatus.UNEXPLAINED
        assert bank.blocked is not None
        assert not bank.blocked.can_be_requested, "this is not fixed by writing to the taxpayer"

    def test_the_books_are_not_read_until_the_accounts_are_classified(self):
        """An account called Sales is sometimes a clearing account, and the
        trial balance does not say which."""
        books = ledger([account("4000", "Revenue", credit=D("1000.00"))])
        results = run(case(books=books, sales=[row("SI-1")], returned=_filed()))
        revenue = _result(results, ReconciliationKind.BOOKS_REVENUE)
        assert revenue.status is ReconciliationStatus.NOT_COMPARABLE
        assert revenue.blocked.blocker is Blocker.MAPPING
        assert "confirmed or proposed as anything this comparison reads" in revenue.blocked.says
        assert "4000 Revenue" in revenue.blocked.says, "the decline names the account it waits on"

    def test_confirming_the_accounts_is_what_lets_the_books_be_read(self):
        books = ledger(
            [
                account(
                    "4000",
                    "Revenue",
                    credit=D("1000.00"),
                    role=AccountRole.REVENUE_TRADING,
                )
            ]
        )
        results = run(case(books=books, sales=[row("SI-1")], returned=_filed()))
        assert _result(results, ReconciliationKind.BOOKS_REVENUE).ran

    def test_a_mapping_blocker_is_not_a_document_request(self):
        """Asking a taxpayer to confirm what their own accounts are for, on
        behalf of the auditor who is meant to decide it, would be absurd."""
        books = ledger([account("4000", "Revenue", credit=D("1000.00"))])
        results = run(case(books=books, sales=[row("SI-1")], returned=_filed()))
        assert DocumentKind.TRIAL_BALANCE not in unlocks(results)


class TestWhatTheFiguresSay:
    def test_agreement_within_tolerance_is_matched(self):
        results = run(
            case(
                sales=[row("SI-1", amount_excl_vat=D("1000.00"), vat_charged=D("150.00"))],
                returned=vat_return(amounts={"total_sales": D("1000.00")}),
            )
        )
        assert _result(results, ReconciliationKind.SALES).status is ReconciliationStatus.MATCHED

    def test_a_difference_the_case_can_account_for_is_explained_not_unexplained(self):
        """Import VAT is on the return and on no invoice line. A bridge that
        closes only because that item was named is a different statement from
        one that closed on its own, and the status says which."""
        results = run(
            case(
                purchases=[row("PI-1", amount_excl_vat=D("1000.00"), vat_charged=D("150.00"))],
                returned=vat_return(
                    vats={"standard_rated_purchases": D("150.00"), "imports_vat_at_customs": D("300.00")}
                ),
            )
        )
        input_vat = _result(results, ReconciliationKind.INPUT_VAT)
        assert input_vat.status is ReconciliationStatus.EXPLAINED
        assert input_vat.bridge.items

    def test_a_residual_that_survives_everything_is_a_question_not_a_finding(self):
        results = run(
            case(
                sales=[row("SI-1", amount_excl_vat=D("1000.00"), vat_charged=D("150.00"))],
                returned=vat_return(amounts={"total_sales": D("90000.00")}),
            )
        )
        sales = _result(results, ReconciliationKind.SALES)
        assert sales.status is ReconciliationStatus.UNEXPLAINED
        assert "does not prove" in sales.spec.means or "not" in sales.spec.means

    def test_a_side_the_documents_do_not_state_is_an_absence_not_a_difference(self):
        """A return that leaves the box empty has not declared nothing."""
        results = run(case(sales=[row("SI-1")], returned=vat_return(amounts={"total_sales": None})))
        sales = _result(results, ReconciliationKind.SALES)
        assert sales.status is ReconciliationStatus.NOT_RUN
        assert "not stated" in sales.blocked.says


class TestTheComparisonsTheGuideAddedToday:
    def test_exports_are_put_against_the_sales_that_charged_no_tax(self):
        """The comparable population, computed rather than read off a treatment
        column: a line that charged tax is not an export whatever it is called."""
        from .spec_fixtures import declaration, export_register

        results = run(
            case(
                sales=[
                    row("SI-1", amount_excl_vat=D("5000.00"), vat_charged=D("0.00")),
                    row("SI-2", amount_excl_vat=D("1000.00"), vat_charged=D("150.00")),
                ],
                exports=export_register([declaration("E-1", customs_duty=None, import_vat=None)]),
                returned=vat_return(),
            )
        )
        exports = _result(results, ReconciliationKind.EXPORTS_VS_SALES)
        assert exports.ran
        assert exports.bridge.declared == D("5000.00"), "the taxed line was left out"

    def test_import_vat_with_no_vat_column_is_not_read_as_no_vat_paid(self):
        from .spec_fixtures import declaration, import_register

        register = import_register([declaration("I-1", import_vat=None)], missing=["import_vat"])
        results = run(case(declarations=register, returned=vat_return()))
        imports = _result(results, ReconciliationKind.IMPORT_VAT_VS_RETURN)
        assert imports.status is ReconciliationStatus.NOT_RUN

    def test_purchases_dated_outside_the_period_are_measured(self):
        results = run(
            case(
                purchases=[
                    row("PI-1", invoice_date=date(2025, 2, 10), vat_charged=D("150.00")),
                    row("PI-2", invoice_date=date(2024, 11, 3), vat_charged=D("450.00")),
                ],
                returned=vat_return(),
            )
        )
        late = _result(results, ReconciliationKind.OUT_OF_PERIOD_PURCHASES)
        assert late.ran
        assert late.bridge.declared == D("450.00")
        assert "not out of order" in late.spec.means or "not an error" in late.spec.means

    def test_a_credit_note_is_identified_by_what_it_references_not_by_its_sign(self):
        """Both conventions for writing one are in use, so a register that
        writes them positive would otherwise show none at all."""
        results = run(
            case(
                sales=[
                    row("SI-1", amount_excl_vat=D("1000.00")),
                    row("CN-1", amount_excl_vat=D("200.00"), original_invoice_number="SI-1"),
                    row("CN-2", amount_excl_vat=D("300.00"), original_invoice_number="SI-9"),
                ],
                returned=vat_return(),
            )
        )
        notes = _result(results, ReconciliationKind.CREDIT_NOTES_VS_SALES)
        assert notes.ran
        assert notes.bridge.declared == D("500.00"), "both notes counted whatever their sign"
        assert notes.bridge.reconstructed == D("200.00"), "only one names an invoice on the file"


def _migrations_touching(enum_name: str):
    """Every migration module that adds a value to one Postgres enum.

    Across all of them rather than the one that created the type, because a
    kind added later is added by a later migration and a test pinned to the
    first would report the second as missing from a deployment that has it.
    """
    import importlib.util
    from pathlib import Path

    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    for path in sorted(versions.glob("*.py")):
        if enum_name not in path.read_text():
            continue
        spec = importlib.util.spec_from_file_location(f"migration_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module


class TestTheMigrationAndTheCodeAgree:
    def test_every_kind_and_status_is_in_the_migration(self):
        """A kind in Python and not in the enum raises on the first round that
        stores it, on a deployment, long after the tests were green."""
        declared: set[str] = set()
        statuses: set[str] = set()
        for module in _migrations_touching("reconciliation_kind"):
            # The migration that created the type lists its members; the ones
            # that widen it list (enum, value) pairs. Both shapes, because both
            # exist and neither is going to be rewritten as the other.
            declared |= set(getattr(module, "_KINDS", ()))
            statuses |= set(getattr(module, "_STATUSES", ()))
            for enum_name, value in getattr(module, "_VALUES", ()):
                if enum_name == "reconciliation_kind":
                    declared.add(value)

        original = {"SALES", "PURCHASE", "OUTPUT_VAT", "INPUT_VAT", "NET_VAT"}
        assert declared | original == {k.value for k in ReconciliationKind}, (
            "a reconciliation kind exists in the code and not in the enum a deployment will have"
        )
        assert statuses == {s.value for s in ReconciliationStatus}


@pytest.mark.parametrize("kind", [k for k in ReconciliationKind if builder_for(k)])
def test_every_built_comparison_survives_an_empty_case(kind):
    """A builder that raises on a case holding nothing takes the round down.

    They are only ever called once the runner has established the evidence is
    present, but a builder is a public function and the cost of proving it is
    total is one parametrised line.
    """
    result = _result(run(case()), kind)
    assert result.status is ReconciliationStatus.NOT_RUN
