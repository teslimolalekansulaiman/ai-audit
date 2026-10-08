"""The same purchase on more than one purchase file.

Every purchase file was compared with its own box and with nothing else, so a
purchase on two of them was supported twice and no comparison said so. They are
now put against each other in one pass, on exact keys, and an overlapping
purchase is reported once with every file it is on - and what it means is left
to the four readings, because the figures cannot settle it.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.domain.documents import DocumentKind
from app.investigation.enums import ReconciliationKind, ReconciliationStatus, SignalOrigin
from app.rules.overlap import overlap
from app.rules.recon_catalogue import spec_for
from app.rules.recon_runner import Blocker, run

from .spec_fixtures import case, row

D = Decimal
KIND = ReconciliationKind.PURCHASE_POPULATION_OVERLAP


def _line(number, supplier="Gulf Supplies", net="1000", when=date(2025, 4, 10), **kwargs):
    return row(
        number,
        counterparty_name=supplier,
        counterparty_tax_id=None,
        invoice_date=when,
        amount_excl_vat=D(net),
        vat_charged=D("0"),
        total_incl_vat=D(net),
        **kwargs,
    )


def _result(ctx):
    [found] = [result for result in run(ctx) if result.kind is KIND]
    return found


REGISTER = [_line("P-1", net="5000", supply_category="Standard rated"), _line("P-2", net="700")]


class TestOnePurchaseOnTwoFiles:
    def test_a_purchase_on_the_register_and_the_exempt_listing_is_found(self):
        result = _result(case(purchases=REGISTER, exempt=[_line("P-1", net="5000")]))
        assert result.status is ReconciliationStatus.OVERLAPPING
        assert result.bridge.unexplained == D("5000.00")

    def test_it_is_one_purchase_however_many_files_it_is_on(self):
        """On the register, the exempt listing and the reverse-charge listing:
        one purchase naming three files, not three pairs."""
        ctx = case(
            purchases=REGISTER,
            exempt=[_line("P-1", net="5000")],
            reverse_charge=[_line("P-1", net="5000")],
        )
        [purchase] = overlap(ctx).found
        assert len(purchase.files) == 3
        assert purchase.counted_more_than_once == D("10000.00")

    def test_the_date_and_the_amount_find_it_under_another_number(self):
        """One file numbers it by the supplier's invoice, another by a voucher."""
        ctx = case(purchases=REGISTER, exempt=[_line("V-99", net="5000")])
        assert len(overlap(ctx).found) == 1

    def test_lines_of_one_invoice_are_one_purchase(self):
        """A register exported a line per item states the purchase once."""
        ctx = case(
            purchases=[_line("P-7", net="600"), _line("P-7", net="400")],
            exempt=[_line("P-7", net="1000")],
        )
        [purchase] = overlap(ctx).found
        assert purchase.counted_more_than_once == D("1000.00")

    def test_what_each_file_says_the_treatment_is_is_shown_and_not_judged(self):
        ctx = case(purchases=REGISTER, exempt=[_line("P-1", net="5000")])
        [purchase] = overlap(ctx).found
        assert purchase.treatments_differ


class TestWhatIsNotAnOverlap:
    def test_nothing_shared_is_matched_and_says_what_that_does_not_prove(self):
        result = _result(case(purchases=REGISTER, exempt=[_line("E-1", supplier="Clinic", net="300")]))
        assert result.status is ReconciliationStatus.MATCHED
        assert "nothing about whether" in spec_for(KIND).means

    def test_two_currencies_are_two_documents(self):
        ctx = case(
            purchases=[_line("P-1", net="5000", invoice_currency="USD")],
            exempt=[_line("P-1", net="5000", invoice_currency="EUR")],
        )
        assert not overlap(ctx).found

    def test_a_currency_stated_on_one_side_only_is_no_difference(self):
        ctx = case(
            purchases=[_line("P-1", net="5000", invoice_currency="USD")],
            exempt=[_line("P-1", net="5000")],
        )
        assert len(overlap(ctx).found) == 1

    def test_nothing_near_is_matched(self):
        """A few days apart under another number may be two purchases."""
        ctx = case(purchases=REGISTER, exempt=[_line("V-99", net="5000", when=date(2025, 4, 12))])
        assert not overlap(ctx).found

    def test_a_number_repeated_within_one_file_is_the_duplicate_checks_question(self):
        ctx = case(purchases=[*REGISTER, _line("P-1", net="5000")], exempt=[_line("E-1", supplier="Clinic")])
        assert not overlap(ctx).found


class TestItDoesNotPassWithoutLooking:
    def test_one_file_is_nothing_to_compare_and_names_what_would_be(self):
        result = _result(case(purchases=REGISTER))
        assert result.status is ReconciliationStatus.NOT_RUN
        assert result.blocked.blocker is Blocker.EVIDENCE
        assert DocumentKind.EXEMPT_PURCHASES in result.blocked.documents
        assert DocumentKind.PURCHASE_REGISTER not in result.blocked.documents

    def test_a_file_stating_no_supplier_takes_no_part_and_is_named(self):
        nameless = [row("E-1", counterparty_name=None, counterparty_tax_id=None)]
        result = _result(case(purchases=REGISTER, exempt=nameless))
        assert result.status is ReconciliationStatus.NOT_RUN
        assert "exempt purchases listing" in result.blocked.says


class TestTheImportListingIsComparedThroughItsRegister:
    def test_a_line_on_the_register_and_the_import_listing_is_the_listing_doing_its_job(self):
        ctx = case(
            purchases=REGISTER, imports=[_line("P-1", net="5000")], exempt=[_line("E-1", supplier="Clinic")]
        )
        found = overlap(ctx)
        assert not found.found
        assert [population.label for population in found.through] == ["the taxpayer's import listing"]

    def test_without_the_register_the_import_listing_stands_in_for_it(self):
        ctx = case(imports=[_line("P-1", net="5000")], exempt=[_line("P-1", net="5000")])
        assert len(overlap(ctx).found) == 1

    def test_the_register_and_its_copy_alone_are_one_file_and_say_so(self):
        result = _result(case(purchases=REGISTER, imports=[_line("P-1", net="5000")]))
        assert result.status is ReconciliationStatus.NOT_RUN
        assert "compared through it" in result.blocked.says


class TestAnOverlapIsNotAResidual:
    def test_any_of_it_concludes_however_small(self):
        """A tolerance would let a small one read as agreement. Its size says
        how much is at stake, not whether it happened."""
        ctx = case(purchases=[_line("P-9", net="0.50")], exempt=[_line("P-9", net="0.50")])
        assert _result(ctx).status is ReconciliationStatus.OVERLAPPING

    def test_the_four_readings_are_the_catalogue_s(self):
        assert spec_for(KIND).explains == (
            "Legitimately present in more than one supporting listing",
            "Classified twice for VAT - the treatments are mutually exclusive",
            "One is supporting detail for the other",
            "A genuine duplicate claim",
        )

    def test_it_claims_no_regulation(self):
        assert spec_for(KIND).legal == ()

    def test_the_purchases_are_named_with_what_each_file_says(self):
        ctx = case(purchases=REGISTER, exempt=[_line("P-1", net="5000")])
        [named] = _result(ctx).bridge.position["purchases"]
        assert named["treatments_differ"] is True
        assert [where["treatment"] for where in named["where"]] == [
            "standard rated",
            "exempt, by being on this listing",
        ]
        assert named["matched_on"] == "the supplier with the invoice number and with the date and the amount"


class TestWhereItIsRead:
    def test_it_is_a_question_and_its_sentence_carries_the_readings(self):
        from app.ai.context import _ANOMALOUS, _reconciliation_sentence
        from app.investigation.models import Reconciliation

        record = Reconciliation(
            kind=KIND,
            status=ReconciliationStatus.OVERLAPPING,
            label="The same purchase on more than one file",
            declared=D("10000.00"),
            reconstructed=D("5000.00"),
            explained=D("0.00"),
            unexplained=D("5000.00"),
            declared_source="",
            reconstructed_source="",
        )
        said = _reconciliation_sentence(record)
        assert ReconciliationStatus.OVERLAPPING in _ANOMALOUS
        assert "5000.00 is stated on more than one file" in said
        assert "unexplained" not in said
        assert "claimed twice" in said and "supporting detail" in said

    def test_it_is_raised_as_two_sources_compared_rather_than_as_a_residual(self):
        from app.ai.context import EvidenceRef, Observation, RefKind
        from app.investigation.signals import from_observations

        [signal] = from_observations(
            [
                Observation(
                    ref=EvidenceRef(RefKind.RECON, KIND.value, 1),
                    label="The same purchase on more than one file",
                    statement="...",
                    anomalous=True,
                    detail={"unexplained": "5000.00"},
                )
            ]
        )
        assert signal.origin is SignalOrigin.CROSS_DOCUMENT_OBSERVATION
        assert signal.cause == f"recon:{KIND.value}"

    def test_the_report_prints_what_was_stated_twice_not_a_residual(self):
        from app.investigation.report import _reconciliation_text

        text = _reconciliation_text(
            [
                {
                    "label": "The same purchase on more than one file",
                    "status": "OVERLAPPING",
                    "declared": "10000.00",
                    "reconstructed": "5000.00",
                    "unexplained": "5000.00",
                    "reconciles": False,
                }
            ]
        )
        assert "stated on more than one file" in text
        assert "unexplained" not in text

    def test_finalizing_with_one_open_is_its_own_warning(self):
        from app.investigation.outcome import _warnings

        codes = [warning.code for warning in _warnings([], [], 0, 0, overlapping_reconciliations=1)]
        assert codes == ["OVERLAPPING_PURCHASE_FILES"]

    def test_two_files_put_it_within_reach_and_one_does_not(self):
        from app.investigation.enums import DatasetKind
        from app.rules.recon_catalogue import lacks, within_reach

        spec = spec_for(KIND)
        assert set(lacks(spec, {DatasetKind.PURCHASE_REGISTER})) == {
            DatasetKind.EXEMPT_PURCHASES,
            DatasetKind.REVERSE_CHARGE_PURCHASES,
            DatasetKind.TAXPAYER_IMPORTS,
        }
        assert KIND in within_reach({DatasetKind.PURCHASE_REGISTER, DatasetKind.EXEMPT_PURCHASES})
