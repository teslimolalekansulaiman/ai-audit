"""The taxpayer's own account of what crossed the border.

Two documents the pack had no slot for. The customs registers are the
declarations the customs system holds; these are what the taxpayer's own books
say about the same movements, and the value of holding both is precisely that
they can disagree. Folding either into the sales or purchase register - which
is where a file with these columns would otherwise land - would count every
export twice against the return and report a difference nobody made.

The other half is three columns. Quantity, unit and a line's stated type are
things a register has always been able to carry and no schema declared, so a
file that had them threw them away on the way in. They are read on every
register now, not only on the two new ones: the gap was in the schema, not in
one taxpayer's export.
"""

from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import (
    ATTACHABLE_KINDS,
    DOCUMENT_KIND_LABELS,
    PINNED_SLOTS,
    DocumentKind,
)
from app.ingest.canonical import TABULAR_KINDS, schema_for
from app.ingest.classify import classify_sheet, compatible
from app.ingest.mapper import negates, normalise_header, score
from app.ingest.registers import parse_register
from app.ingest.tabular import _identity_fields
from app.investigation.enums import REGISTER_DATASETS, DatasetKind
from app.probes.spec import DATASET_FIELDS, ProbeField, fields_for

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The header row of a real export listing, as a taxpayer sends it. Used here
#: as one worked example of an Arabic register - nothing below is keyed to it,
#: and the vocabulary it exercises is generated rather than transcribed.
ARABIC_EXPORT_HEADER = [
    "تاريخ الفاتورة",
    "رقم الفاتورة",
    "اسم العميل",
    "الرقم الضريبي للعميل",
    "الإجمالي غير شامل للضريبة",
    "ضريبة القيمة المضافة",
    "الاجمالي شامل الضريبة",
    "الكمية",
    "الوحدة",
    "النوع",
]

ARABIC_EXPORT_ROWS = [
    [
        "2025-01-15",
        "EX-0001",
        "Acme Trading",
        "300000000000003",
        "1000.00",
        "0.00",
        "1000.00",
        "10",
        "CTN",
        "بضائع",
    ],
    [
        "2025-02-11",
        "EX-0002",
        "Beta Logistics",
        "300000000000003",
        "2000.00",
        "0.00",
        "2000.00",
        "4",
        "KG",
        "بضائع",
    ],
]


def _book(rows: list[list], name: str = "Sheet1") -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


TRADE_LISTINGS = (DocumentKind.TAXPAYER_IMPORTS, DocumentKind.TAXPAYER_EXPORTS)


class TestTheSlotsExist:
    @pytest.mark.parametrize("kind", TRADE_LISTINGS)
    def test_the_slot_is_shown_before_anything_is_dropped_on_it(self, kind):
        """A slot only reachable by already knowing it exists is not a slot."""
        assert kind in PINNED_SLOTS
        assert kind in ATTACHABLE_KINDS

    @pytest.mark.parametrize("kind", TRADE_LISTINGS)
    def test_the_label_does_not_read_as_the_customs_register(self, kind):
        """The distinction the auditor has to make is who produced the file."""
        label = DOCUMENT_KIND_LABELS[kind]
        assert "taxpayer" in label.lower()
        assert label != DOCUMENT_KIND_LABELS[DocumentKind.CUSTOMS_IMPORT]
        assert label != DOCUMENT_KIND_LABELS[DocumentKind.CUSTOMS_EXPORT]

    def test_they_are_their_own_populations(self):
        """Merged into a register, every export would be counted twice."""
        assert DatasetKind.TAXPAYER_IMPORTS is not DatasetKind.PURCHASE_REGISTER
        assert DatasetKind.TAXPAYER_EXPORTS is not DatasetKind.SALES_REGISTER
        assert DatasetKind.TAXPAYER_IMPORTS in REGISTER_DATASETS
        assert DatasetKind.TAXPAYER_EXPORTS in REGISTER_DATASETS

    @pytest.mark.parametrize("kind", TRADE_LISTINGS)
    def test_the_direction_decides_which_party_the_counterparty_is(self, kind):
        """An export names a customer and an import names a supplier."""
        names = {field.name for field in schema_for(kind)}
        if kind is DocumentKind.TAXPAYER_EXPORTS:
            assert "customer_name" in names and "vendor_name" not in names
        else:
            assert "vendor_name" in names and "customer_name" not in names

    @pytest.mark.parametrize("kind", TABULAR_KINDS)
    def test_every_tabular_kind_says_what_identifies_one_of_its_rows(self, kind):
        """The default is no identity, and no identity discards every row.

        A kind added to the tabular list without one parses to an empty
        population with a per-row reason nobody reads - a file that mapped
        perfectly and analysed nothing.
        """
        identity = _identity_fields(kind)
        assert identity, f"{kind} has no field that says a row is a record"
        declared = {field.name for field in schema_for(kind)}
        assert set(identity) <= declared, f"{kind} identifies rows by a field it does not declare"


class TestTheFileIsRead:
    def test_an_arabic_export_listing_parses_end_to_end(self):
        parsed = parse_register(
            _book([ARABIC_EXPORT_HEADER, *ARABIC_EXPORT_ROWS]),
            DocumentKind.TAXPAYER_EXPORTS,
            "Sheet1",
        )
        assert parsed.error is None
        assert parsed.unmapped_columns == []
        assert [row.invoice_number for row in parsed.rows] == ["EX-0001", "EX-0002"]
        assert parsed.total_amount == Decimal("3000.00")
        assert parsed.total_gross == Decimal("3000.00")

    def test_the_three_new_columns_reach_the_rows(self):
        parsed = parse_register(
            _book([ARABIC_EXPORT_HEADER, *ARABIC_EXPORT_ROWS]),
            DocumentKind.TAXPAYER_EXPORTS,
            "Sheet1",
        )
        first = parsed.rows[0]
        assert first.quantity == Decimal("10")
        assert first.unit_of_measure == "CTN"
        assert first.line_type

    def test_the_type_column_is_not_read_as_the_vat_treatment(self):
        """A header saying "type" does not say which kind of type it means.

        Bound to supply_category it would put whatever the column holds into
        every rate check on the file. It is stored under its own name until
        somebody says what it is.
        """
        parsed = parse_register(
            _book([ARABIC_EXPORT_HEADER, *ARABIC_EXPORT_ROWS]),
            DocumentKind.TAXPAYER_EXPORTS,
            "Sheet1",
        )
        bound = {match.field for match in parsed.matches}
        assert "line_type" in bound
        assert "supply_category" not in bound
        assert all(row.supply_category is None for row in parsed.rows)

    def test_a_register_with_no_such_columns_is_unaffected(self):
        """The three are not expected, so their absence is not a gap."""
        parsed = parse_register(
            _book(
                [
                    [
                        "Invoice Number",
                        "Invoice Date",
                        "Customer Name",
                        "Customer VAT Number",
                        "Net Amount",
                        "VAT Amount",
                        "Total",
                    ],
                    ["SI-0001", "2025-01-15", "Acme", "300000000000003", "1000.00", "150.00", "1150.00"],
                ]
            ),
            DocumentKind.SALES_REGISTER,
            "Sheet1",
        )
        assert parsed.error is None
        assert "quantity" not in parsed.missing_fields
        assert "unit_of_measure" not in parsed.missing_fields
        assert "line_type" not in parsed.missing_fields
        assert parsed.rows[0].quantity is None

    @pytest.mark.parametrize("kind", (DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER))
    def test_the_ordinary_registers_gained_the_columns_too(self, kind):
        """The gap was in the schema, not in one taxpayer's export."""
        names = {field.name for field in schema_for(kind)}
        assert {"quantity", "unit_of_measure", "line_type"} <= names


class TestNegationIsNotOverlap:
    """A header that negates its alias overlaps it almost completely.

    Both strong signals in the scorer are signals about shared text, and the
    word that reverses a header is one token against several that do not. This
    is the whole reason an export listing headed "total excluding tax" had its
    net column claimed by gross and reported missing.
    """

    def test_a_negated_header_does_not_score_as_its_opposite(self):
        assert score(normalise_header("total excluding vat"), "total") == 0.0
        assert score(normalise_header("الإجمالي غير شامل للضريبة"), "الإجمالي") == 0.0

    def test_the_guard_does_not_fire_when_both_sides_negate(self):
        assert score(normalise_header("amount excluding vat"), "amount excl vat") > 0.6

    def test_an_exact_alias_still_wins_however_it_is_worded(self):
        assert score(normalise_header("Non Recoverable Amount"), "non recoverable amount") == 1.0

    def test_negation_is_read_in_either_language(self):
        assert negates("total excluding vat")
        assert negates("الإجمالي غير شامل للضريبة")
        assert not negates("total including vat")
        assert not negates("الاجمالي شامل الضريبة")

    def test_both_directions_of_the_arabic_total_are_bound_separately(self):
        parsed = parse_register(
            _book([ARABIC_EXPORT_HEADER, *ARABIC_EXPORT_ROWS]),
            DocumentKind.TAXPAYER_EXPORTS,
            "Sheet1",
        )
        bound = {match.field: match.source_header for match in parsed.matches}
        assert bound["net_consideration"] == "الإجمالي غير شامل للضريبة"
        assert bound["gross_amount"] == "الاجمالي شامل الضريبة"


class TestWhichSlotASheetLandsIn:
    def test_a_sheet_that_names_its_direction_is_read_as_the_listing(self):
        found = classify_sheet("Exports", [ARABIC_EXPORT_HEADER, *ARABIC_EXPORT_ROWS * 2])
        assert found.kind is DocumentKind.TAXPAYER_EXPORTS

    def test_a_plain_register_is_not_dragged_off_its_own_slot(self):
        """The listings carry the register's columns and nothing else.

        Scored like a register they would tie with it on every sales file, and
        a tie is an ambiguity handed to an auditor who had nothing to decide.
        """
        rows = [
            [
                "Invoice Number",
                "Invoice Date",
                "Customer Name",
                "Customer VAT Number",
                "Net Amount",
                "VAT Amount",
                "Total",
            ],
            *[["SI-0001", "2025-01-15", "Acme", "300000000000003", "1000.00", "150.00", "1150.00"]] * 4,
        ]
        assert classify_sheet("Sales Register", rows).kind is DocumentKind.SALES_REGISTER
        assert classify_sheet("Purchases", rows).kind is DocumentKind.PURCHASE_REGISTER


class TestDroppingItOnTheSlot:
    """A drop target is the auditor's answer, and the columns cannot contradict it.

    An import listing *is* a purchase register by structure. A detection that
    reads it as one is not a second opinion to weigh against the slot it was
    dropped on; it is the only reading those columns could ever support, and
    holding the file so somebody can choose between the two is a question with
    no evidence behind it.
    """

    def test_a_listing_and_its_register_do_not_contradict_each_other(self):
        assert compatible(DocumentKind.TAXPAYER_IMPORTS, DocumentKind.PURCHASE_REGISTER)
        assert compatible(DocumentKind.TAXPAYER_EXPORTS, DocumentKind.SALES_REGISTER)
        # Symmetric: the relation is that one filters the other, either way round.
        assert compatible(DocumentKind.SALES_REGISTER, DocumentKind.TAXPAYER_EXPORTS)

    def test_the_mis_click_that_matters_is_still_caught(self):
        """Sales filed as purchases puts input VAT on the output side."""
        assert not compatible(DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER)
        assert not compatible(DocumentKind.TAXPAYER_EXPORTS, DocumentKind.PURCHASE_REGISTER)
        assert not compatible(DocumentKind.TAXPAYER_IMPORTS, DocumentKind.SALES_REGISTER)

    def test_a_reading_that_could_not_commit_never_objects(self):
        assert compatible(DocumentKind.TAXPAYER_IMPORTS, None)


class TestWhatCanBeAskedOfThem:
    @pytest.mark.parametrize("dataset", (DatasetKind.TAXPAYER_IMPORTS, DatasetKind.TAXPAYER_EXPORTS))
    def test_a_probe_can_read_them(self, dataset):
        """Otherwise the investigation can reason about the file and not test it."""
        assert fields_for(dataset)
        assert DATASET_FIELDS[dataset] == DATASET_FIELDS[DatasetKind.SALES_REGISTER]

    def test_the_three_new_columns_can_be_asked_about(self):
        register = fields_for(DatasetKind.SALES_REGISTER)
        assert ProbeField.QUANTITY in register
        assert ProbeField.UNIT_OF_MEASURE in register
        assert ProbeField.LINE_TYPE in register

    def test_a_probe_cannot_reach_them_on_a_document_that_has_no_such_column(self):
        assert ProbeField.QUANTITY not in fields_for(DatasetKind.BANK_STATEMENT)
        assert ProbeField.LINE_TYPE not in fields_for(DatasetKind.TRIAL_BALANCE)


class TestTheFileReachesTheCase:
    @pytest.mark.parametrize(
        ("kind", "header"),
        (
            (
                "TAXPAYER_EXPORTS",
                ARABIC_EXPORT_HEADER,
            ),
            (
                "TAXPAYER_IMPORTS",
                [
                    "Invoice Date",
                    "Supplier Invoice Number",
                    "Supplier Name",
                    "Supplier VAT Number",
                    "Amount Excl VAT",
                    "VAT Amount",
                    "Total Incl VAT",
                    "Quantity",
                    "Unit Type",
                    "Line Type",
                ],
            ),
        ),
    )
    async def test_the_slot_reports_what_was_read(self, client, case_id, kind, header):
        rows = [
            [
                "2025-01-15",
                "TR-0001",
                "Acme",
                "300000000000003",
                "1000.00",
                "150.00",
                "1150.00",
                "10",
                "CTN",
                "Goods",
            ],
            [
                "2025-02-11",
                "TR-0002",
                "Beta",
                "300000000000003",
                "2000.00",
                "300.00",
                "2300.00",
                "4",
                "KG",
                "Goods",
            ],
        ]
        if kind == "TAXPAYER_EXPORTS":
            rows = ARABIC_EXPORT_ROWS
        await _upload(client, case_id, kind, f"{kind.lower()}.xlsx", _book([header, *rows]))

        response = await client.get(f"/api/cases/{case_id}/investigation/summary")
        assert response.status_code == 200, response.text
        slot = next(s for s in response.json()["pack"] if s["document_kind"] == kind)
        assert slot["pinned"] is True
        assert slot["sheets"], "the file was attached to the slot it was uploaded against"

    async def test_the_two_slots_are_on_the_screen_before_anything_is_uploaded(self, client, case_id):
        response = await client.get(f"/api/cases/{case_id}/investigation/summary")
        assert response.status_code == 200, response.text
        shown = {slot["document_kind"] for slot in response.json()["pack"] if slot["pinned"]}
        assert "TAXPAYER_IMPORTS" in shown
        assert "TAXPAYER_EXPORTS" in shown
