"""A register supplied as two sheets is one register.

The school's sales register arrived as one workbook with two worksheets: the
zero-rated supplies on one and the standard-rated on the other. They were merged
by hand to investigate the case, and what the platform did with them was an open
question - reading only the first would have understated sales by SAR 69,645 and
lost every standard-rated line, which is a quarter's output tax vanishing
without a word.

It merges them, and this is what says so. ``sheets_for`` returns every confirmed,
included worksheet assigned to a kind and ``rebuild_dataset`` parses all of them
into one dataset, so the rules see one register whatever shape the export took.

The condition is worth stating because it is the half that can still go wrong:
*confirmed*. A sheet nobody has assigned contributes nothing rather than
contributing on the strength of a detection nobody looked at - which is right,
and which means the thing to check on a two-sheet workbook is that both sheets
were assigned, not that the merge happened.
"""

from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

HEADERS = [
    "Invoice Number",
    "Invoice Date",
    "Customer Name",
    "Customer VAT Number",
    "Description",
    "Net Amount",
    "VAT Amount",
    "Total",
]

#: Zero-rated tuition on one sheet, standard-rated on the other - the shape the
#: file that raised this arrived in.
EXEMPT = [
    HEADERS,
    [
        "INV-0001",
        "2025-01-15",
        "Family A",
        "300000000000003",
        "Primary tuition",
        "10000.00",
        "0.00",
        "10000.00",
    ],
    [
        "INV-0002",
        "2025-02-11",
        "Family B",
        "300000000000003",
        "Kindergarten tuition",
        "6000.00",
        "0.00",
        "6000.00",
    ],
]
STANDARD = [
    HEADERS,
    [
        "INV-0101",
        "2025-01-20",
        "Family C",
        "300000000000003",
        "Primary tuition",
        "2000.00",
        "300.00",
        "2300.00",
    ],
]


def _two_sheet_book() -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in (("Exempt", EXEMPT), ("Standard", STANDARD)):
        sheet = book.create_sheet(name)
        for line in rows:
            sheet.append(line)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _upload_and_confirm(client, case_id) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "SALES_REGISTER"},
        files=[("files", ("register.xlsx", _two_sheet_book(), XLSX))],
    )
    assert response.status_code == 201, response.text
    confirmed = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert confirmed.status_code == 200, confirmed.text
    summary = await client.get(f"/api/cases/{case_id}/investigation/summary")
    assert summary.status_code == 200, summary.text
    return next(slot for slot in summary.json()["pack"] if slot["document_kind"] == "SALES_REGISTER")


class TestBothSheetsReachTheRegister:
    async def test_the_workbook_parses(self, client, case_id):
        slot = await _upload_and_confirm(client, case_id)
        assert slot["parse_status"] == "PARSED", slot.get("parse_error")

    async def test_both_sheets_are_assigned_to_the_register(self, client, case_id):
        slot = await _upload_and_confirm(client, case_id)
        assert len(slot["sheets"]) == 2, slot["sheets"]

    async def test_every_line_of_both_is_in_the_dataset(self, client, case_id):
        """Two plus one. Reading only the first sheet loses the standard-rated
        population entirely, and with it every riyal of output tax."""
        await _upload_and_confirm(client, case_id)
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.investigation.enums import DatasetKind
        from app.investigation.models import Dataset, RegisterRow

        async with SessionLocal() as session:
            dataset = await session.scalar(
                select(Dataset).where(
                    Dataset.kind == DatasetKind.SALES_REGISTER, Dataset.is_current.is_(True)
                )
            )
            assert dataset is not None
            rows = await session.scalar(
                select(func.count()).select_from(RegisterRow).where(RegisterRow.dataset_id == dataset.id)
            )
            total = await session.scalar(
                select(func.sum(RegisterRow.amount_excl_vat)).where(RegisterRow.dataset_id == dataset.id)
            )
        assert rows == 3
        assert total == Decimal("18000.00")

    async def test_the_standard_rated_sheet_is_not_the_one_dropped(self, client, case_id):
        """The specific loss this was about: the smaller sheet carries all of
        the tax, so losing it reads as a taxpayer with no output VAT at all."""
        await _upload_and_confirm(client, case_id)
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.investigation.enums import DatasetKind
        from app.investigation.models import Dataset, RegisterRow

        async with SessionLocal() as session:
            dataset = await session.scalar(
                select(Dataset).where(
                    Dataset.kind == DatasetKind.SALES_REGISTER, Dataset.is_current.is_(True)
                )
            )
            vat = await session.scalar(
                select(func.sum(RegisterRow.vat_charged)).where(RegisterRow.dataset_id == dataset.id)
            )
        assert vat == Decimal("300.00")
