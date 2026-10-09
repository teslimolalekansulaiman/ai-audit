"""What an import declaration's card says the border expected.

The authority's customs VAT extract carries, per declaration, the VAT that was
due and the VAT that was collected - and no value. A declaration with 81,127.13
due and nothing collected showed on its card as "Value 540,847.53" and "VAT
0.00": an import carrying no tax, at a value the file never stated. Both were
the engine reading the file correctly and saying so badly. The value is worked
out from the expected VAT at the rate in force on the declaration's date, and
the VAT shown was what was paid.

The card now shows what was paid beside what was expected, and says the value
was worked out. An extract with no expected column says nothing about it.
"""

import io
from datetime import datetime

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

HEADERS = [
    "DEC TN Number",
    "DEC Type code",
    "Import Name",
    "Currency",
    "Hijri Paydate",
    "Gregorian Date",
    "VAT Amount",
    "Total Expected VAT amount",
]


def book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def _card(client, case_id: str, rows: list[list]) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "CUSTOMS_IMPORT"},
        files=[("files", ("imports.xlsx", book(rows), XLSX))],
    )
    assert response.status_code == 201, response.text
    summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
    return next(slot for slot in summary["pack"] if slot["document_kind"] == "CUSTOMS_IMPORT")


@pytest.mark.asyncio
class TestPaidBesideExpected:
    async def test_the_card_carries_both(self, client, case_id):
        rows = [
            HEADERS,
            ["221133", " 1", "AA Company", "SAR", "1446-12-21", datetime(2025, 6, 16), 0, 81127.13],
            ["221134", " 1", "AA Company", "SAR", "1446-12-25", datetime(2025, 6, 20), 1500, 1500],
        ]
        card = await _card(client, case_id, rows)

        assert card["status"] == "VALIDATED"
        assert card["total_vat"] == "1500.00", "what was paid"
        assert card["expected_vat"] == "82627.13", "what the border expected"

    async def test_and_says_the_value_was_worked_out(self, client, case_id):
        line = ["221133", " 1", "AA Company", "SAR", "1446-12-21", datetime(2025, 6, 16), 0, 81127.13]
        card = await _card(client, case_id, [HEADERS, line])

        assert card["total_amount"] == "540847.53"
        assert card["value_derived"] is True

    async def test_an_extract_without_the_expected_column_says_nothing_about_it(self, client, case_id):
        rows = [
            [*HEADERS[:-1], "Customs Value"],
            ["221133", " 1", "AA Company", "SAR", "1446-12-21", datetime(2025, 6, 16), 0, 540847.53],
        ]
        card = await _card(client, case_id, rows)

        assert card["expected_vat"] is None
        assert card["value_derived"] is False
