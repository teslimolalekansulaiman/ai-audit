"""The exempt box had nothing it could be put against, and a file read twice.

Two things, and they arrived together because the same file carries both.

**A population with no slot.** Box 12 is the sum of five boxes and exempt
purchases is one of them, so the purchase comparison asks the purchase register
to account for them. The register is the input-tax population and so the one
place those lines are not - a taxpayer who files them apart has a register that
does not carry them, and the whole of the exempt population reads as
unexplained purchase difference. Folded in they would be worse: a share of an
input-tax total nobody can single out again. So the listing is a document of
its own, and the purchase comparison names it the way the sales comparison
already names the export listing.

**A column supplied twice.** A register exported from a system holding a
foreign currency beside the reporting one carries every money column in both,
and the normaliser drops the currency - which is right for matching a heading
against a vocabulary nobody writes one into, and leaves the pair
indistinguishable. The file was refused for three columns it carried: "Required
column(s) could not be identified: net consideration, input vat, gross amount".
The currency is the answer rather than the obstacle, because the return is a
riyal document and the riyal column is the one anything here can compare.

Nothing below is keyed to the file that exposed either. The headings are
generated from the shape, the currency pairs are enumerated rather than
transcribed, and the one worked example is there because a real total is the
only thing that proves the figures were read and not merely bound.
"""

import pathlib
from datetime import date
from decimal import Decimal

import pytest

from app.ai.sweep import _VALUED, READS_AS_LINES
from app.domain.documents import (
    ATTACHABLE_KINDS,
    CORE_PACK,
    DOCUMENT_KIND_LABELS,
    PINNED_SLOTS,
    DocumentKind,
)
from app.ingest.canonical import (
    PURCHASE_FIELDS,
    TABULAR_KINDS,
    Need,
    field_for,
    required_fields,
    schema_for,
)
from app.ingest.classify import compatible
from app.ingest.mapper import Resolution, map_headers
from app.ingest.registers import parse_register
from app.ingest.tabular import _identity_fields
from app.investigation.enums import (
    RECONCILIATION_SIDES,
    REGISTER_DATASETS,
    DatasetKind,
    ExplanationCategory,
    ReconciliationAvailability,
    ReconciliationKind,
    ReconciliationSide,
)
from app.investigation.ingestion import _TABULAR, DOCUMENT_TO_DATASET
from app.investigation.service import _BRIDGE_LABELS, _MEASURES
from app.probes.engine import DATE_COLUMN
from app.probes.spec import fields_for
from app.rules.coverage import _SOURCES
from app.rules.engine import _DATASET_FOR
from app.rules.recon_bridges import exempt_purchases_vs_return, reverse_charge_listing_vs_return
from app.rules.recon_catalogue import spec_for
from app.rules.recon_runner import _BUILDERS, _DOCUMENT_FOR
from app.rules.reconciliation import BRIDGE_SOURCES, purchase_bridge

from .spec_fixtures import context, register, row, vat_return

D = Decimal
PERIOD = (date(2025, 4, 1), date(2025, 6, 30))

LISTING = DocumentKind.EXEMPT_PURCHASES
POPULATION = DatasetKind.EXEMPT_PURCHASES

REVERSE_CHARGE = DocumentKind.REVERSE_CHARGE_PURCHASES
REVERSE_CHARGE_POPULATION = DatasetKind.REVERSE_CHARGE_PURCHASES

#: Both listings of purchases the supplier charged no tax on. One is exempt and
#: the other is reverse charged, and everything about how they are read is the
#: same: the purchase register's vocabulary, its identity field, a pinned slot,
#: a comparison against the one box that states that population. What differs
#: is the box - box 11 states no tax and box 9 states a great deal of it - and
#: that difference is tested where it lives, on the comparisons.
UNTAXED_LISTINGS = (DocumentKind.EXEMPT_PURCHASES, DocumentKind.REVERSE_CHARGE_PURCHASES)


# --------------------------------------------------------------- the slot
class TestTheSlotExists:
    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_it_is_shown_before_anything_is_dropped_on_it(self, kind):
        """A slot only reachable by already knowing it exists is not a slot."""
        assert kind in PINNED_SLOTS
        assert kind in ATTACHABLE_KINDS

    def test_each_label_says_which_population_it_is(self):
        """The distinction an auditor has to make is which of the three a file
        belongs to, and three purchase-shaped slots make that harder, not
        easier."""
        labels = [DOCUMENT_KIND_LABELS[kind] for kind in UNTAXED_LISTINGS]

        assert all(labels)
        assert DOCUMENT_KIND_LABELS[DocumentKind.PURCHASE_REGISTER] not in labels
        assert len(set(labels)) == len(labels)

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_a_case_without_one_is_still_ready_to_begin(self, kind):
        """Pinned is not core. The readiness message counts the absences of the
        three documents the VAT arithmetic is built on and explains them, and a
        fourth would manufacture a readiness failure out of a document most
        files will not have."""
        assert kind not in CORE_PACK

    @pytest.mark.parametrize("population", [POPULATION, REVERSE_CHARGE_POPULATION], ids=lambda k: k.value)
    def test_it_is_its_own_population(self, population):
        """Merged into the purchase register it is a share of an input-tax
        total nobody can single out again."""
        assert population is not DatasetKind.PURCHASE_REGISTER
        assert population in REGISTER_DATASETS

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_a_sheet_filed_here_that_reads_as_a_purchase_register_is_not_a_contradiction(self, kind):
        """It carries the register's columns and nothing that distinguishes it,
        so a confident reading of one is a reading of both. Without the pair, a
        file an auditor placed correctly is held as a disagreement and never
        reaches a dataset."""
        assert compatible(kind, DocumentKind.PURCHASE_REGISTER)

    def test_but_the_two_listings_are_not_each_other(self):
        """They are the same shape and not the same population: one box states
        no tax and the other states the tax the taxpayer owes on it. A
        detection of one satisfying a slot for the other would move a
        self-accounted population onto the exempt box and lose the tax."""
        assert not compatible(LISTING, REVERSE_CHARGE)


class TestEveryRegisterIsWiredTheSameWay:
    """The registries a register population has to appear in, checked over all
    of them rather than over the new one.

    Each omission below fails silently and most fail toward a false pass: a
    population absent from the coverage sources produces no coverage row, so a
    verdict is read against columns nobody reported; one absent from the
    reconciliation runner's document map reports a document never uploaded as a
    document held and silent. A list restated in nine places is a file parsed
    into rows nothing ever reads.
    """

    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_the_dataset_names_the_document_it_came_from(self, dataset):
        assert dataset in _DOCUMENT_FOR

    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_the_document_names_the_dataset_it_becomes(self, dataset):
        document = _DOCUMENT_FOR[dataset]
        assert DOCUMENT_TO_DATASET[document] is dataset
        assert _DATASET_FOR[document] is dataset
        assert _SOURCES[document] == (dataset, "rows")

    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_it_is_read_as_a_table_against_a_schema(self, dataset):
        document = _DOCUMENT_FOR[dataset]
        assert document in TABULAR_KINDS
        assert document in _TABULAR
        assert schema_for(document)
        assert _identity_fields(document)

    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_a_probe_can_be_put_to_it(self, dataset):
        """An empty field set refuses every probe when the spec is read, and
        takes the population out of the vocabulary a model is told it can ask
        about - a document nobody can ask about is never asked about."""
        assert fields_for(dataset)
        assert dataset in DATE_COLUMN

    @pytest.mark.parametrize("dataset", REGISTER_DATASETS)
    def test_a_line_reading_pass_can_draw_rows_and_price_them(self, dataset):
        assert dataset in READS_AS_LINES
        assert dataset in _VALUED


# ------------------------------------------------------------- the schema
class TestTheSchemaAsksOnlyForWhatTheListingHas:
    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_it_speaks_the_purchase_register_s_vocabulary(self, kind):
        """Not a copy of it. Whatever header a purchase register learns, this
        learns, because it is the same document with one treatment kept."""
        declared = {field.name: field.aliases for field in schema_for(kind)}
        base = {field.name: field.aliases for field in PURCHASE_FIELDS}
        assert declared == base

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_a_listing_is_not_refused_for_carrying_no_tax_column(self, kind):
        """The population is defined by carrying no recoverable tax. Demanding
        the column would refuse the document for being what it says it is."""
        assert "input_vat" not in required_fields(kind)
        assert field_for(DocumentKind.PURCHASE_REGISTER, "input_vat").need is Need.REQUIRED

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_the_amount_stated_once_is_both_figures(self, kind):
        """With no tax on the line the net and the gross are one number, so a
        listing stating it once has stated both."""
        assert "gross_amount" not in required_fields(kind)
        assert field_for(DocumentKind.PURCHASE_REGISTER, "gross_amount").need is Need.REQUIRED

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    @pytest.mark.parametrize("name", ["input_vat", "gross_amount"])
    def test_relaxed_is_not_dropped(self, name, kind):
        """Both stay expected columns, so an absent one is reported as the gap
        it is and the checks it cost are named. A listing with no tax column is
        how an auditor would see that input tax was claimed on an exempt
        purchase, and saying nothing about the column would leave that check
        declining with nothing on the screen to explain why."""
        assert field_for(kind, name).expected is True

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    def test_it_names_a_supplier(self, kind):
        names = {field.name for field in schema_for(kind)}
        assert "vendor_name" in names and "customer_name" not in names

    def test_the_two_share_one_schema_rather_than_a_copy_of_it(self):
        """The property is one fact about both - the supplier charged nothing -
        so it is stated once. What the tax column *means* differs sharply and
        that belongs to the rules and the screen, not to the schema."""
        assert schema_for(LISTING) is schema_for(REVERSE_CHARGE)


# --------------------------------------------------------------- the file
#: The shape a real exempt listing arrives in: identifying columns, then every
#: money column twice - once in the currency the invoice was issued in and once
#: in riyals. Generated from the shape rather than transcribed, so nothing here
#: is tuned to one taxpayer's export.
IDENTIFYING = [
    "Application Name",
    "TAX Rate Code",
    "Supplier Name",
    "Description of the service",
    "Invoice No.",
    "Invoice Date",
    "Country",
    "Tax Rate",
    "Invoice CCY",
    "Exchange rate",
]


def money_columns(*currencies: str) -> list[str]:
    """``Line Amount``, ``VAT`` and ``Invoice Amount``, once per currency."""
    return [
        f"{stem} ({currency})" for currency in currencies for stem in ("Line Amount", "VAT", "Invoice Amount")
    ]


def listing_book(currencies: tuple[str, ...], rows: list[tuple[str, str, str]]) -> bytes:
    """A workbook of ``rows``, each figure repeated in every currency given.

    The riyal figure is the one written in the riyal columns and a different
    figure is written in the others, so a test asserting a total is asserting
    which column was read rather than only that something parsed.
    """
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(IDENTIFYING + money_columns(*currencies))
    for index, (reference, net, foreign) in enumerate(rows, start=1):
        line: list[object] = [
            "Payable",
            "Exempt",
            f"Supplier {index}",
            "Profit notice",
            reference,
            "2025-04-07",
            "KSA",
            0,
            "USD",
            3.75,
        ]
        for currency in currencies:
            amount = net if currency.lower() in {"sar", "ر.س"} else foreign
            line += [float(amount), "-", float(amount)]
        sheet.append(line)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


#: Eight lines coming to 14,643,920.90 - a real listing's total, kept because a
#: figure that round-trips through the parser is the only proof the riyal column
#: was the one summed.
LINES = [
    ("Wakala-Apr25-S", "2072135.40", "552569.44"),
    ("ANB-EBL-Int-Apr25", "2146811.85", "572483.16"),
    ("Murabaha-Apr25", "1893204.10", "504854.43"),
    ("Sukuk-May25", "1750880.25", "466901.40"),
    ("Wakala-May25-S", "2001455.70", "533721.52"),
    ("ANB-EBL-Int-May25", "1788250.05", "476866.68"),
    ("Murabaha-Jun25", "1455199.80", "388053.28"),
    ("Sukuk-Jun25", "1535983.75", "409595.67"),
]
TOTAL = D("14643920.90")


class TestTheFileIsRead:
    def test_a_listing_parses_to_its_riyal_total(self):
        parsed = parse_register(listing_book(("SAR", "CCY"), LINES), LISTING, "Sheet1")

        assert parsed.error is None
        assert len(parsed.rows) == len(LINES)
        assert parsed.total_amount == TOTAL

    def test_a_dash_where_the_tax_would_be_is_no_tax_rather_than_zero(self):
        """Absent and zero produce the same arithmetic and mean opposite
        things. A listing stating no tax has stated nothing, not nil."""
        parsed = parse_register(listing_book(("SAR",), LINES), LISTING, "Sheet1")

        assert {line.vat_charged for line in parsed.rows} == {None}

    def test_the_treatment_the_taxpayer_wrote_is_carried_through(self):
        parsed = parse_register(listing_book(("SAR",), LINES), LISTING, "Sheet1")

        assert {line.supply_category for line in parsed.rows} == {"Exempt"}

    def test_a_listing_with_no_tax_column_at_all_still_parses(self):
        """What the relaxed schema is for. Refusing this file would refuse it
        for being a listing of purchases that carry no tax."""
        from io import BytesIO

        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.append(["Supplier Name", "Invoice No.", "Invoice Date", "Line Amount (SAR)"])
        for reference, net, _ in LINES:
            sheet.append([f"Supplier {reference}", reference, "2025-04-07", float(net)])
        buffer = BytesIO()
        book.save(buffer)

        parsed = parse_register(buffer.getvalue(), LISTING, "Sheet1")

        assert parsed.error is None
        assert parsed.total_amount == TOTAL
        # And the absence is named, which is what the slot card reads to decide
        # whether to show a tax figure at all: the sum is nil either way, and a
        # nil from a column nobody supplied reads as a listing confirmed to
        # carry no tax.
        assert "input_vat" in parsed.missing_fields

    def test_a_listing_that_states_its_tax_column_does_not_report_it_absent(self):
        """The other side of the line above, and the reason the card can trust
        it: a column of dashes was read and summed to nothing."""
        parsed = parse_register(listing_book(("SAR",), LINES), LISTING, "Sheet1")

        assert "input_vat" not in parsed.missing_fields
        assert parsed.total_vat == D("0.00")

    def test_the_second_currency_is_kept_beside_the_riyals_and_never_read_as_them(self):
        """The record has to show the file carried two and which was read. The
        riyal columns are the figures every check reads; the foreign ones are
        kept as the foreign figures beside them, which is what lets a
        conversion be checked; and a foreign column with no field of its own
        is still reported rather than silently dropped."""
        parsed = parse_register(listing_book(("SAR", "CCY"), LINES), LISTING, "Sheet1")
        bound = {binding.field: binding.header for binding in parsed.mapping.bindings if binding.bound}

        assert bound["net_consideration"] == "Line Amount (SAR)"
        assert bound["foreign_net_amount"] == "Line Amount (CCY)"
        assert "Invoice Amount (CCY)" in parsed.unmapped_columns


# ---------------------------------------------------- one figure, two columns
IDENTITY_HEADERS = ["Supplier Name", "Invoice No.", "Invoice Date"]
MONEY_FIELDS = ("net_consideration", "input_vat", "gross_amount")


def bound(headers: list[str], kind: DocumentKind = LISTING) -> dict[str, str]:
    """What each money field bound to, by the heading as written."""
    mapping = map_headers(IDENTITY_HEADERS + headers, kind)
    return {
        binding.field: binding.header
        for binding in mapping.bindings
        if binding.field in MONEY_FIELDS and binding.resolution is not Resolution.AMBIGUOUS
    }


def unresolved(headers: list[str], kind: DocumentKind = LISTING) -> set[str]:
    mapping = map_headers(IDENTITY_HEADERS + headers, kind)
    return {
        binding.field
        for binding in mapping.bindings
        if binding.field in MONEY_FIELDS and binding.resolution is Resolution.AMBIGUOUS
    }


class TestTwoCurrenciesForOneFigure:
    @pytest.mark.parametrize("foreign", ["USD", "EUR", "CCY", "GBP"])
    def test_the_riyal_column_is_the_one_read(self, foreign):
        """Whatever the other one is. The return is a riyal document and every
        box on it is a riyal figure, so of two columns holding the same amount
        the riyal one is the one anything here can compare."""
        assert bound(money_columns("SAR", foreign)) == {
            "net_consideration": "Line Amount (SAR)",
            "input_vat": "VAT (SAR)",
            "gross_amount": "Invoice Amount (SAR)",
        }

    def test_the_column_order_does_not_decide_it(self):
        """A coin toss on which column came first is what this replaced."""
        assert bound(money_columns("USD", "SAR")) == bound(money_columns("SAR", "USD"))

    @pytest.mark.parametrize("riyal", ["SAR", "ر.س", "ريال", "﷼"])
    def test_the_riyal_is_recognised_however_the_header_writes_it(self, riyal):
        assert bound(money_columns(riyal, "USD"))["net_consideration"] == f"Line Amount ({riyal})"

    def test_two_letters_inside_another_word_are_not_a_currency(self):
        """رسوم - fees - carries the riyal's two letters and names no currency,
        and is a heading a register really uses. One that happens to contain
        them must not win a tie over one that says nothing at all, which would
        be picking a column on a coincidence."""
        from app.ingest.mapper import _RIYAL

        assert not _RIYAL.search("رسوم الخدمة")
        assert not _RIYAL.search("Caesar total")
        assert _RIYAL.search("المبلغ بالريال")

    def test_an_explicit_riyal_column_beats_an_unmarked_one(self):
        """Two columns, one of which says it is in the currency the return is
        in. That one has evidence and the other has none."""
        headers = ["Line Amount", "VAT", "Invoice Amount", *money_columns("SAR")]

        assert bound(headers)["net_consideration"] == "Line Amount (SAR)"

    def test_two_foreign_columns_are_a_question_rather_than_a_guess(self):
        """Nothing here can pick between them, and an unanswered question goes
        to the auditor rather than to a rule for choosing one."""
        assert unresolved(money_columns("USD", "EUR")) == set(MONEY_FIELDS)

    def test_a_purchase_register_in_two_currencies_is_read_the_same_way(self):
        """The fix is in the mapper, so it is not about one document kind. A
        purchase register carrying both was refused for three columns it
        supplied."""
        mapping = map_headers(IDENTITY_HEADERS + money_columns("SAR", "USD"), DocumentKind.PURCHASE_REGISTER)

        assert mapping.failure() is None
        assert bound(money_columns("SAR", "USD"), DocumentKind.PURCHASE_REGISTER) == {
            "net_consideration": "Line Amount (SAR)",
            "input_vat": "VAT (SAR)",
            "gross_amount": "Invoice Amount (SAR)",
        }

    def test_a_riyal_column_the_file_never_fills_holds_no_figures_to_prefer(self):
        """The tie is broken on which column carries amounts first, and only
        then on the currency. A blank riyal column beside a filled foreign one
        would otherwise bind a population of nothing."""
        headers = IDENTITY_HEADERS + money_columns("SAR", "USD")
        riyal = {index for index, header in enumerate(headers) if "(SAR)" in header}
        filled = frozenset(index for index in range(len(headers)) if index not in riyal)

        mapping = map_headers(headers, LISTING, filled=filled)
        net = next(b for b in mapping.bindings if b.field == "net_consideration")

        assert net.header == "Line Amount (USD)"


# ------------------------------------------------- the box and the listing
BOX_11 = {"exempt_purchases": TOTAL, "total_purchases": TOTAL + D("100000.00")}


def exempt_row(reference: str, amount: str) -> object:
    return row(
        reference,
        amount_excl_vat=D(amount),
        vat_charged=None,
        total_incl_vat=D(amount),
        implied_vat_rate=None,
        vat_rate=None,
        supply_category="Exempt",
        invoice_date=date(2025, 5, 1),
    )


def exempt_listing(total: str = str(TOTAL), lines: int = 8):
    each = (D(total) / lines).quantize(D("0.01"))
    rows = [exempt_row(f"EX-{index:04d}", str(each)) for index in range(lines - 1)]
    rows.append(exempt_row(f"EX-{lines:04d}", str(D(total) - each * (lines - 1))))
    return register(rows, kind=POPULATION)


class TestTheComparisonAgainstTheBox:
    def test_the_catalogue_declares_it_and_names_both_sides(self):
        spec = spec_for(ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN)

        assert spec is not None
        assert spec.requires == frozenset({POPULATION, DatasetKind.VAT_RETURN})
        assert set(spec.unlocked_by) == {LISTING, DocumentKind.VAT_RETURN}

    def test_it_runs_today_rather_than_waiting_on_a_population_being_identified(self):
        """Its three neighbours are partial because each has to find its
        population inside the purchase register first. This one does not: the
        taxpayer did the classifying by filing the listing."""
        spec = spec_for(ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN)

        assert spec.availability is ReconciliationAvailability.READY
        assert spec.needs == ()

    def test_it_claims_no_regulatory_basis(self):
        """An issue is allowed to have no basis. It is not allowed to have one
        we made up, and nothing in the corpus this platform reads covers exempt
        supplies."""
        assert spec_for(ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN).legal == ()

    def test_it_sits_under_purchases_and_measures_a_value(self):
        """No border is crossed, and the box sits in the purchases section. The
        population is defined by carrying no tax, so there is no tax edge to
        draw beside the value."""
        kind = ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN
        assert RECONCILIATION_SIDES[kind] is ReconciliationSide.PURCHASES
        assert _MEASURES[kind] == "base"
        assert _BRIDGE_LABELS[kind]

    def test_a_reader_can_open_either_side_of_it(self):
        """Absent from the source table, the drill-down reports the figure as
        computed from the two sides below it - false of a figure that is a sum
        of rows somebody can look at."""
        source = BRIDGE_SOURCES[ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN]

        assert source.dataset is POPULATION
        assert source.field == "amount_excl_vat"
        assert source.boxes == ("exempt_purchases",)

    def test_the_builder_puts_the_box_against_the_listing(self):
        bridge = exempt_purchases_vs_return(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(amounts=BOX_11, period=PERIOD),
                    POPULATION: exempt_listing(),
                },
            )
        )

        assert bridge.declared == TOTAL
        assert bridge.reconstructed == TOTAL
        assert "8 line(s)" in bridge.reconstructed_source

    def test_it_is_registered_where_the_runner_looks_for_it(self):
        assert ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN in _BUILDERS

    def test_an_empty_box_is_a_side_not_stated_rather_than_a_zero(self):
        """A zero here would manufacture a difference the size of the listing
        out of a box nobody filled in."""
        bridge = exempt_purchases_vs_return(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(amounts={}, period=PERIOD),
                    POPULATION: exempt_listing(),
                },
            )
        )

        assert bridge.declared is None

    def test_with_no_listing_there_is_nothing_to_compare(self):
        bridge = exempt_purchases_vs_return(
            context(
                period=PERIOD,
                **{DatasetKind.VAT_RETURN: vat_return(amounts=BOX_11, period=PERIOD)},
            )
        )

        assert bridge is None


# --------------------------------------------- the total the box sits inside
def taxed(reference: str, amount: str, vat: str) -> object:
    return row(
        reference,
        amount_excl_vat=D(amount),
        vat_charged=D(vat),
        total_incl_vat=D(amount) + D(vat),
        invoice_date=date(2025, 5, 1),
    )


def purchases(*, listed: str | None, register_rows=None):
    datasets = {
        DatasetKind.VAT_RETURN: vat_return(amounts=BOX_11, period=PERIOD),
        DatasetKind.PURCHASE_REGISTER: register(
            register_rows if register_rows is not None else [taxed("P-1", "100000.00", "15000.00")],
            kind=DatasetKind.PURCHASE_REGISTER,
        ),
    }
    if listed is not None:
        datasets[POPULATION] = exempt_listing(listed)
    return purchase_bridge(context(period=PERIOD, **datasets))


class TestThePurchaseTotalAccountsForTheListing:
    def test_the_register_is_still_asked_to_account_for_the_total(self):
        """Narrowing the comparison to the standard-rated box would make it
        reconcile and answer a question nobody asked."""
        bridge = purchases(listed=str(TOTAL))

        assert bridge.declared == TOTAL + D("100000.00")
        assert bridge.reconstructed == D("100000.00")

    def test_the_listing_accounts_for_the_difference_rather_than_removing_it(self):
        bridge = purchases(listed=str(TOTAL))

        assert bridge.explained == TOTAL
        assert bridge.unexplained == D("0.00")

    def test_the_item_says_which_document_accounts_for_it(self):
        item = purchases(listed=str(TOTAL)).items[0]

        assert item.category is ExplanationCategory.CLASSIFICATION
        assert "exempt purchase listing" in item.source
        assert "8 line(s)" in item.source

    def test_with_no_listing_the_whole_difference_stands(self):
        """The case that makes this safe. A taxpayer declaring 14.6 million of
        exempt purchases and supplying nothing for them has not reconciled, and
        an item drawn from box 11 alone would have said they had."""
        bridge = purchases(listed=None)

        assert bridge.items == []
        assert bridge.unexplained == TOTAL

    def test_a_register_already_carrying_the_lines_gets_no_item(self):
        """An item on top would subtract them twice and report a reconciled
        file as 14.6 million over."""
        bridge = purchases(
            listed=str(TOTAL),
            register_rows=[
                taxed("P-1", "100000.00", "15000.00"),
                exempt_row("EX-0001", str(TOTAL)),
            ],
        )

        assert bridge.items == []

    def test_a_return_declaring_no_exempt_purchases_gets_no_item(self):
        bridge = purchase_bridge(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(
                        amounts={"total_purchases": D("100000.00"), "exempt_purchases": D("0.00")},
                        period=PERIOD,
                    ),
                    DatasetKind.PURCHASE_REGISTER: register(
                        [taxed("P-1", "100000.00", "15000.00")], kind=DatasetKind.PURCHASE_REGISTER
                    ),
                    POPULATION: exempt_listing(),
                },
            )
        )

        assert bridge.items == []

    def test_an_empty_listing_is_not_a_document(self):
        bridge = purchase_bridge(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(amounts=BOX_11, period=PERIOD),
                    DatasetKind.PURCHASE_REGISTER: register(
                        [taxed("P-1", "100000.00", "15000.00")], kind=DatasetKind.PURCHASE_REGISTER
                    ),
                    POPULATION: register([], kind=POPULATION),
                },
            )
        )

        assert bridge.items == []


# ----------------------------------------------- the box that states a tax
RC_BOX = D("286875.00")
RC_TAX = D("43031.25")


def reverse_charge_listing(total: str = str(RC_BOX), lines: int = 4):
    each = (D(total) / lines).quantize(D("0.01"))
    rows = [exempt_row(f"RC-{index:04d}", str(each)) for index in range(lines - 1)]
    rows.append(exempt_row(f"RC-{lines:04d}", str(D(total) - each * (lines - 1))))
    return register(rows, kind=REVERSE_CHARGE_POPULATION)


class TestTheBoxThatStatesATaxOfItsOwn:
    """The reverse-charge listing, and the one way it is not its sibling.

    Box 11 states a value and no tax. Box 9 states a value and the tax the
    taxpayer owes on it, which no supplier charged and no document they could
    send carries - the listing's tax column is empty by definition. So the
    comparison is drawn on the value, and the tax is shown rather than
    compared.
    """

    @staticmethod
    def _bridge(*, listed: str | None = str(RC_BOX), declared=RC_BOX, tax=RC_TAX):
        datasets = {
            DatasetKind.VAT_RETURN: vat_return(
                amounts={} if declared is None else {"imports_reverse_charge": declared},
                vats={} if tax is None else {"imports_reverse_charge": tax},
                period=PERIOD,
            )
        }
        if listed is not None:
            datasets[REVERSE_CHARGE_POPULATION] = reverse_charge_listing(listed)
        return reverse_charge_listing_vs_return(context(period=PERIOD, **datasets))

    def test_the_catalogue_declares_it_and_names_both_sides(self):
        spec = spec_for(ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)

        assert spec is not None
        assert spec.requires == frozenset({REVERSE_CHARGE_POPULATION, DatasetKind.VAT_RETURN})
        assert spec.availability is ReconciliationAvailability.READY
        assert spec.needs == ()

    def test_it_is_not_the_comparison_that_reads_the_register_s_marked_lines(self):
        """Two questions about one subject, and the older one is still held for
        want of anything able to read a register's treatment words. Its label
        was a bare prefix of this one's, two rows apart on the same side."""
        older = ReconciliationKind.REVERSE_CHARGE_VS_RETURN
        mine = ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN

        assert spec_for(older).requires != spec_for(mine).requires
        assert spec_for(older).needs and not spec_for(mine).needs
        assert not _BRIDGE_LABELS[mine].startswith(_BRIDGE_LABELS[older])

    def test_the_comparison_is_drawn_on_the_value(self):
        bridge = self._bridge()

        assert bridge.declared == RC_BOX
        assert bridge.reconstructed == RC_BOX
        assert "4 line(s)" in bridge.reconstructed_source

    def test_the_declared_tax_is_not_put_against_a_listing_that_cannot_carry_it(self):
        """The whole of it would read as unaccounted for, on every file that
        was prepared correctly. Unlike its sibling, where the box states no tax
        either and the comparison would merely report a match."""
        assert _MEASURES[ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN] == "base"
        assert self._bridge().unexplained == D("0.00")

    def test_the_tax_is_shown_beside_the_value_rather_than_hidden(self):
        """Naming the box on the source table is what puts it on the screen:
        the drill-down opens a box's amount and its VAT together."""
        source = BRIDGE_SOURCES[ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN]

        assert source.dataset is REVERSE_CHARGE_POPULATION
        assert source.boxes == ("imports_reverse_charge",)

    def test_an_empty_box_is_a_side_not_stated_rather_than_a_zero(self):
        assert self._bridge(declared=None).declared is None

    def test_with_no_listing_there_is_nothing_to_compare(self):
        assert self._bridge(listed=None) is None


class TestTheRegisterIsNettedOnceHoweverManyListingsArrive:
    """The arithmetic that breaks the moment the second listing exists.

    Each box is a component of the declared total the purchase register does
    not carry, so each adds to what the listings account for. The term netted
    off is the register's own lines charging no tax, and it belongs to the
    register: netted once per box it comes off twice, and the bridge reports a
    difference the size of it on a file that reconciles exactly.
    """

    #: A register of 100,000 taxed and 50,000 untaxed, against boxes of 200,000
    #: exempt and 300,000 reverse charge with both listings attached. Box 12 is
    #: the sum of the components, so the whole 500,000 is accounted for bar the
    #: register's own zero-rated lines.
    BOXES = {
        "total_purchases": D("650000.00"),
        "exempt_purchases": D("200000.00"),
        "imports_reverse_charge": D("300000.00"),
    }

    @staticmethod
    def _bridge(*, exempt: bool, reverse: bool):
        datasets = {
            DatasetKind.VAT_RETURN: vat_return(
                amounts=TestTheRegisterIsNettedOnceHoweverManyListingsArrive.BOXES, period=PERIOD
            ),
            DatasetKind.PURCHASE_REGISTER: register(
                [taxed("P-1", "100000.00", "15000.00"), exempt_row("P-2", "50000.00")],
                kind=DatasetKind.PURCHASE_REGISTER,
            ),
        }
        if exempt:
            datasets[POPULATION] = exempt_listing("200000.00")
        if reverse:
            datasets[REVERSE_CHARGE_POPULATION] = reverse_charge_listing("300000.00")
        return purchase_bridge(context(period=PERIOD, **datasets))

    def test_two_listings_do_not_subtract_the_register_twice(self):
        """An item per listing, each netting the same 50,000, leaves 100,000
        unexplained - the untaxed lines counted a second time - on a file where
        every figure ties."""
        bridge = self._bridge(exempt=True, reverse=True)

        assert bridge.explained == D("450000.00")
        assert bridge.unexplained == D("50000.00")

    def test_one_item_for_one_cause(self):
        """The cause is that the taxpayer files these populations apart, which
        is one cause however many of them there are."""
        bridge = self._bridge(exempt=True, reverse=True)

        assert len(bridge.items) == 1

    def test_the_item_names_every_listing_behind_it(self):
        item = self._bridge(exempt=True, reverse=True).items[0]

        assert "exempt purchase listing" in item.source
        assert "reverse-charge purchase listing" in item.source
        assert "lines charging no tax" in item.source

    @pytest.mark.parametrize(
        ("exempt", "reverse", "explained"),
        [(True, False, "150000.00"), (False, True, "250000.00")],
        ids=["exempt only", "reverse charge only"],
    )
    def test_one_listing_accounts_for_its_own_box_and_no_more(self, exempt, reverse, explained):
        """The register is netted once either way, so a case holding one
        listing is unchanged by the other existing."""
        assert self._bridge(exempt=exempt, reverse=reverse).explained == D(explained)

    def test_with_neither_the_whole_difference_stands(self):
        bridge = self._bridge(exempt=False, reverse=False)

        assert bridge.items == []
        assert bridge.unexplained == D("500000.00")


# ---------------------------------------------------------------- the screen
class TestTheBoxIsOnTheScreen:
    """The whole of the request, end to end: a box an auditor can see before
    they have anything to put in it, and a file they can put in it."""

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    async def test_the_slot_is_shown_before_anything_is_uploaded(self, client, case_id, kind):
        response = await client.get(f"/api/cases/{case_id}/investigation/summary")

        assert response.status_code == 200, response.text
        shown = {slot["document_kind"] for slot in response.json()["pack"] if slot["pinned"]}
        assert kind.value in shown

    @pytest.mark.parametrize("kind", UNTAXED_LISTINGS, ids=lambda k: k.value)
    async def test_the_slot_reports_the_riyal_total_of_what_was_read(self, client, case_id, kind):
        from .conftest import attach

        await attach(client, case_id, kind.value, "listing.xlsx", listing_book(("SAR", "USD"), LINES))

        response = await client.get(f"/api/cases/{case_id}/investigation/summary")
        assert response.status_code == 200, response.text
        slot = next(s for s in response.json()["pack"] if s["document_kind"] == kind.value)

        assert slot["sheets"], "the file was attached to the slot it was uploaded against"
        assert slot["invoice_count"] == len(LINES)
        assert Decimal(slot["total_amount"]) == TOTAL


# ------------------------------------------------------------- the database
class TestTheDatabaseKnowsEveryNameTheCodeDoes:
    """A kind in Python that no migration names is one a deployment's enum has
    never heard of.

    The suite cannot catch this incidentally: the test schema is built from the
    models rather than by running the migrations, so ``CREATE TYPE`` is emitted
    from the live Python enum and every value is present whether a migration
    adds it or not. It is green here and raises on the first row stored against
    a real Postgres - which is the silent false pass of working rule 2 applied
    to the schema itself.

    Read off the migration text rather than off a database, because the
    question is what a deployment that has run them will hold.
    """

    @staticmethod
    def _migrated() -> str:
        versions = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions"
        return "\n".join(path.read_text(encoding="utf-8") for path in sorted(versions.glob("*.py")))

    @pytest.mark.parametrize(
        "enum", [DocumentKind, DatasetKind, ReconciliationKind], ids=lambda e: e.__name__
    )
    def test_every_member_is_named_by_a_migration(self, enum):
        migrated = self._migrated()
        absent = [
            member.value
            for member in enum
            if f"'{member.value}'" not in migrated and f'"{member.value}"' not in migrated
        ]
        assert not absent, f"{enum.__name__}: no migration adds {absent} to the database's enum"
