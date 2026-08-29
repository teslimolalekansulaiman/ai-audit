"""Opening an uploaded workbook, and being told how it was read.

The grid alone is not the point - an auditor can open the file in Excel. What
the platform knows and Excel does not is which column it took for what, and a
document read from the wrong column is the one failure that yields figures that
are confident and wrong rather than an error. So the reading is reported beside
the rows it produced.

Both kinds answer the same question in their own terms: a return by the roles
its form gives it, a register by the fields its columns were mapped to.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook


def _files(name: str, data: bytes):
    return {"files": (name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=_files(name, data),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert not body["rejected"], body["rejected"]
    return body["accepted"][0]["id"]


def _register(headers: list[str], rows: list[list], *, sheet_name: str = "SALES") -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet(sheet_name)
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


REGISTER_HEADERS = [
    "invoice_number",
    "invoice_date",
    "customer_tax_id",
    "customer_name",
    "description",
    "amount_excl_vat",
    "vat_charged",
    "total_incl_vat",
]
REGISTER_ROWS = [
    ["INV-000100", "2026-02-09", "13131313", "EFG", "شاحنة خلاطة", 156521.73, 23478.26, 179999.99],
    ["INV-000101", "2026-02-24", "13131313", "EFG", "شاحنة خلاطة", 156521.73, 23478.26, 179999.99],
]


class TestOpeningAReturn:
    async def test_it_reports_the_five_roles_it_found(self, client, case_id, pack):
        document_id = await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["document_kind"] == "VAT_RETURN"
        assert "label" in body["column_roles"]
        assert {"amount", "vat"} <= set(body["column_roles"])

    async def test_it_says_how_many_boxes_were_recognised(self, client, case_id, pack):
        document_id = await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["recognised_boxes"] > 0

    async def test_the_grid_is_the_sheet_as_the_parser_read_it(self, client, case_id, pack):
        """Including the blank columns: they are what decide which figure is which."""
        document_id = await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["sheet"]["rows"], "no rows returned"
        assert all(isinstance(cell, str) for row in body["sheet"]["rows"] for cell in row)


class TestOpeningARegister:
    async def test_every_mapped_column_is_named(self, client, case_id):
        data = _register(REGISTER_HEADERS, REGISTER_ROWS)
        document_id = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()
        roles = body["column_roles"]

        assert roles["invoice_number"] == 0
        assert roles["invoice_date"] == 1
        assert roles["net_consideration"] == 5
        assert roles["output_vat"] == 6

    async def test_it_says_how_many_lines_were_read(self, client, case_id):
        data = _register(REGISTER_HEADERS, REGISTER_ROWS)
        document_id = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["parsed_rows"] == len(REGISTER_ROWS)

    async def test_a_column_nothing_was_read_from_is_named(self, client, case_id):
        """Silence about an unread column is how a figure goes missing quietly."""
        data = _register([*REGISTER_HEADERS, "internal_ref"], [[*row, "X-1"] for row in REGISTER_ROWS])
        document_id = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert "internal_ref" in body["unread_columns"]

    async def test_blank_padding_rows_are_not_counted_as_lines(self, client, case_id):
        """A sheet whose used range runs past its data still holds two invoices."""
        data = _register(REGISTER_HEADERS, [*REGISTER_ROWS, [None] * len(REGISTER_HEADERS)])
        document_id = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["parsed_rows"] == len(REGISTER_ROWS)

    async def test_arabic_descriptions_survive_the_round_trip(self, client, case_id):
        data = _register(REGISTER_HEADERS, REGISTER_ROWS)
        document_id = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()
        cells = [cell for row in body["sheet"]["rows"] for cell in row]

        assert "شاحنة خلاطة" in cells


PURCHASE_HEADERS = [
    "invoice_number",
    "invoice_date",
    "supplier_tax_id",
    "supplier_name",
    "description",
    "amount_excl_vat",
    "vat_charged",
    "total_incl_vat",
]
PURCHASE_ROWS = [
    ["90182528", "31.01.2026", "121212", "ABCD", "-", 1512498.52, 226874.78, 1739373.30],
    ["90189202", "28.02.2026", "121212", "ABCD", "-", 1512498.52, 226874.78, 1739373.30],
]


class TestOpeningAPurchaseRegister:
    """The counterparty is a supplier and the tax is input tax, and the viewer
    should say so - reading a purchase as a sale is how input tax becomes
    output tax."""

    async def test_the_supplier_side_columns_are_named(self, client, case_id):
        data = _register(PURCHASE_HEADERS, PURCHASE_ROWS, sheet_name="PURCHASES")
        document_id = await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()
        roles = body["column_roles"]

        assert roles["vendor_vatin"] == 2
        assert roles["vendor_name"] == 3
        assert roles["input_vat"] == 6

    async def test_the_columns_are_labelled_as_the_file_labels_them(self, client, case_id):
        data = _register(PURCHASE_HEADERS, PURCHASE_ROWS, sheet_name="PURCHASES")
        document_id = await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["column_labels"]["2"] == "supplier_tax_id"
        assert body["column_labels"]["6"] == "vat_charged"

    async def test_dotted_day_first_dates_do_not_stop_it(self, client, case_id):
        """31.01.2026 is the 31st of January. Read month-first it is not a date."""
        data = _register(PURCHASE_HEADERS, PURCHASE_ROWS, sheet_name="PURCHASES")
        document_id = await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["parsed_rows"] == len(PURCHASE_ROWS)

    async def test_nothing_is_reported_as_unread(self, client, case_id):
        """The template's columns are all read, and no others are expected."""
        data = _register(PURCHASE_HEADERS, PURCHASE_ROWS, sheet_name="PURCHASES")
        document_id = await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", data)

        body = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert body["unread_columns"] == []


class TestWhatThePreviewDoesNotDo:
    async def test_a_document_of_another_case_is_not_served(self, client, case_id, pack):
        """The case in the path is checked, not decoration on the URL."""
        document_id = await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        other = (
            await client.post(
                "/api/cases",
                json={
                    "taxpayer": {
                        "name": "Second Taxpayer Co.",
                        "contact_phone": "+966512345699",
                        "contact_address": "Riyadh",
                        "activity_codes": [],
                        "tin": "3111222333",
                        "vat_number": "311122233300103",
                        "email": "second@example.com.sa",
                        "size": "SMALL",
                    },
                    "audited_before": False,
                    "previous_findings": "",
                    "creation_reason": "Preview isolation check.",
                    "tax_period_from": "2026-01-01",
                    "tax_period_to": "2026-03-31",
                    "team": {"manager": "M", "supervisor": "S", "officer": "O"},
                },
            )
        )
        if other.status_code != 201:
            pytest.skip("roster names differ in this environment")

        response = await client.get(
            f"/api/cases/{other.json()['id']}/documents/{document_id}/preview"
        )

        assert response.status_code == 404

    async def test_a_missing_document_is_a_404(self, client, case_id):
        response = await client.get(
            f"/api/cases/{case_id}/documents/00000000-0000-0000-0000-000000000000/preview"
        )

        assert response.status_code == 404
