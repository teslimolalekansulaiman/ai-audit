"""A reading only an auditor could give.

Every question asked of a file's wordings - is this purchase restricted, is
this deposit a customer receipt - was answered by a model and then agreed or
corrected by the auditor. Where no model had read a wording the auditor could
do neither: the screen offered the wording and its answers, and the route said
"no reading for that wording". With no model configured, or a call that failed,
a car on a construction company's purchase register and every deposit on its
statement stayed unanswerable on the platform by anybody.

The auditor's answer is now recorded as the reading, marked as theirs from the
start and confirmed, for any wording the case's own documents carry - and only
those, because a reading is kept for the taxpayer and read on every later case.
"""

from __future__ import annotations

from io import BytesIO
from urllib.parse import quote

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.investigation import receipts
from app.investigation.enums import RoleSource
from app.investigation.models import ReceiptReading
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY, OWNER_FUNDING, RECEIPT_QUESTION_KEY

from .conftest import attach

pytestmark = pytest.mark.anyio

WHO = {"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"}


def _book(rows: list[list]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Sheet1")
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


PURCHASES = _book(
    [
        [
            "Invoice No",
            "Invoice Date",
            "Supplier",
            "Supplier VAT Number",
            "Description",
            "Net",
            "VAT",
            "Total",
        ],
        ["P-1", "2025-01-10", "Motors Co", "300000000000003", "Land Cruiser", 1347826.09, 202173.91, 1550000],
        ["P-2", "2025-02-10", "Steel Co", "300000000000003", "Rebar", 100000, 15000, 115000],
    ]
)

STATEMENT = _book(
    [
        ["Date", "Description", "Debit", "Credit", "Balance"],
        ["2025-01-05", "Owner transfer", None, 1550000, 1550000],
        ["2025-02-05", "Tax refund", None, 88695.65, 1638695.65],
    ]
)


async def _stored(question: str, key: str) -> ReceiptReading | None:
    from app.db import SessionLocal

    async with SessionLocal() as session:
        return await session.scalar(
            select(ReceiptReading).where(
                ReceiptReading.question == question, ReceiptReading.fingerprint == key
            )
        )


async def _purchases(client, case_id) -> dict[str, str]:
    await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", PURCHASES)
    view = (
        await client.get(f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}")
    ).json()
    assert all(row["label"] == "" for row in view["wordings"]), "the premise: nothing has read them"
    return {row["wording"]: row["key"] for row in view["wordings"]}


class TestAPurchaseNobodyRead:
    async def test_the_auditor_answers_it_on_the_readings_card(self, client, case_id):
        keys = await _purchases(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/label",
            json={"key": keys["Land Cruiser"], "label": "ENGAGES", "reason": "A passenger vehicle."},
            headers=WHO,
        )
        assert response.status_code == 200, response.text
        assert response.json()["confirmed"] is True

        stored = await _stored(DEDUCTIBILITY_QUESTION_KEY, keys["Land Cruiser"])
        assert stored is not None
        assert stored.label == "ENGAGES"
        assert stored.wording == "Land Cruiser"
        assert stored.reason == "A passenger vehicle."
        assert stored.proposed_from is RoleSource.AUDITOR
        assert stored.confirmed_by == "s.aljuhani@zatca.test"

    async def test_and_on_the_purchases_route(self, client, case_id):
        keys = await _purchases(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/purchases/{quote(keys['Rebar'], safe='')}/label",
            json={"label": "NOT_ENGAGED"},
        )
        assert response.status_code == 200, response.text
        stored = await _stored(DEDUCTIBILITY_QUESTION_KEY, keys["Rebar"])
        assert stored.proposed_from is RoleSource.AUDITOR
        assert stored.confirmed

    async def test_the_card_then_shows_it_answered(self, client, case_id):
        keys = await _purchases(client, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/label",
            json={"key": keys["Land Cruiser"], "label": "ENGAGES"},
        )
        view = (
            await client.get(f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}")
        ).json()
        row = next(r for r in view["wordings"] if r["key"] == keys["Land Cruiser"])
        assert (row["label"], row["confirmed"]) == ("ENGAGES", True)

    async def test_a_wording_no_document_carries_is_refused(self, client, case_id):
        await _purchases(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/label",
            json={"key": "a yacht", "label": "ENGAGES"},
        )
        assert response.status_code == 404
        assert "not on any document of this case" in response.json()["detail"]
        assert await _stored(DEDUCTIBILITY_QUESTION_KEY, "a yacht") is None


class TestAReadingAModelGave:
    async def test_correcting_it_keeps_who_read_it_first(self, client, case_id, session):
        keys = await _purchases(client, case_id)
        from app.models import AuditCase

        case = await session.get(AuditCase, case_id)
        wording = receipts.Wording(text="Land Cruiser", key=keys["Land Cruiser"])
        await receipts.record(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY, wording, None)
        await session.commit()

        response = await client.post(
            f"/api/cases/{case_id}/investigation/readings/15/{DEDUCTIBILITY_QUESTION_KEY}/label",
            json={"key": keys["Land Cruiser"], "label": "ENGAGES"},
        )
        assert response.status_code == 200, response.text
        stored = await _stored(DEDUCTIBILITY_QUESTION_KEY, keys["Land Cruiser"])
        assert stored.label == "ENGAGES"
        assert stored.proposed_from is RoleSource.MODEL


class TestADepositNobodyRead:
    async def test_the_auditor_answers_it(self, client, case_id):
        await attach(client, case_id, "BANK_STATEMENT", "statement.xlsx", STATEMENT)
        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        keys = {row["wording"]: row["key"] for row in view["wordings"]}
        assert keys, "the premise: the statement's credits are on the screen"

        response = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/{quote(keys['Owner transfer'], safe='')}/label",
            json={"label": "EXCLUDED", "excluded_under": OWNER_FUNDING},
        )
        assert response.status_code == 200, response.text
        stored = await _stored(RECEIPT_QUESTION_KEY, keys["Owner transfer"])
        assert stored.proposed_from is RoleSource.AUDITOR
        assert stored.label == "EXCLUDED"
        assert stored.disqualifier == OWNER_FUNDING
