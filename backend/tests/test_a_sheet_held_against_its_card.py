"""A sheet held against the card it was dropped on, and who settles it.

A purchase register whose export heads its supplier column "customer name" was
dropped on the purchase register card and held: its headings read as a sales
register. Two things then went wrong with settling it, and neither was about
the file.

The question was asked out of sight. Choosing a type for the held sheet put
the reason prompt at the top of the tab, far above the sheet the type was
chosen for, so choosing one looked like it did nothing.

And the one-click accept settled it the other way. "Confirm detected" accepts
what each waiting sheet was read as, and this sheet was read as a sales
register - so one click would have filed the purchase register as sales, the
exact error the hold is there to prevent, without a question. A sheet held
against its card is a disagreement between the auditor and the reading, and
only the auditor settles it.
"""

import io

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A register whose counterparty column says "customer", whatever it holds.
CUSTOMER_HEADED = [
    ["Invoice No", "Date", "VAT No", "Customer Name", "Net", "VAT", "Total"],
    [1, "2025-01-04", "300000000000003", "A", 1000, 150, 1150],
    [2, "2025-01-05", "300000000000003", "A", 2000, 300, 2300],
    [3, "2025-01-06", "311111111100003", "B", 3000, 450, 3450],
]


def book(rows: list[list], tab: str = "Sheet1") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = tab
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def _drop(client, case_id: str, kind: str | None, rows: list[list], tab: str = "Sheet1") -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind} if kind else {},
        files=[("files", ("register.xlsx", book(rows, tab), XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _summary(client, case_id: str) -> dict:
    return (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()


def _slot(summary: dict, kind: str) -> dict:
    return next(slot for slot in summary["pack"] if slot["document_kind"] == kind)


@pytest.mark.asyncio
class TestTheCardItWasDroppedOnIsKept:
    async def test_the_held_sheet_says_which_card_and_what_it_reads_as(self, client, case_id):
        await _drop(client, case_id, "PURCHASE_REGISTER", CUSTOMER_HEADED)

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        consistency = sheet["consistency"]
        assert consistency["verdict"] == "CONTRADICTED"
        assert consistency["stated"] == "PURCHASE_REGISTER"
        assert consistency["suggests"] == "SALES_REGISTER"
        assert "names the customer" in consistency["reason"]

    async def test_a_sheet_filed_on_its_card_carries_no_hold(self, client, case_id):
        heading = ["Invoice No", "Date", "VAT No", "Supplier Name", "Net", "VAT", "Total"]
        rows = [heading, *CUSTOMER_HEADED[1:]]
        await _drop(client, case_id, "PURCHASE_REGISTER", rows)

        summary = await _summary(client, case_id)
        assert summary["unassigned"] == []
        (sheet,) = _slot(summary, "PURCHASE_REGISTER")["sheets"]
        assert sheet["consistency"] == {}


@pytest.mark.asyncio
class TestConfirmingWhatWasDetectedDoesNotSettleIt:
    async def test_the_held_sheet_is_left_for_the_auditor(self, client, case_id):
        await _drop(client, case_id, "PURCHASE_REGISTER", CUSTOMER_HEADED)

        response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["confirmed"] == 0
        assert [sheet["sheet_name"] for sheet in body["needs_attention"]] == ["Sheet1"]

        summary = await _summary(client, case_id)
        assert _slot(summary, "SALES_REGISTER")["sheets"] == [], "not filed as the sales register it reads as"
        assert [sheet["sheet_name"] for sheet in summary["unassigned"]] == ["Sheet1"]

    async def test_a_sheet_read_without_a_card_is_still_confirmed_in_one_click(self, client, case_id):
        """The bulk accept exists for workbooks the engine read correctly; it still works."""
        await _drop(client, case_id, None, CUSTOMER_HEADED, tab="Sales")

        response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
        assert response.json()["confirmed"] == 1
        assert len(_slot(await _summary(client, case_id), "SALES_REGISTER")["sheets"]) == 1

    async def test_a_weak_reading_confirmed_in_one_click_is_read(self, client, case_id):
        """A sheet read too weakly to be proposed arrives left out of the pack.
        Confirming its kind in one click counted it as confirmed and left it
        out: in the waiting list still, feeding nothing."""
        deposits = [[None, None, "المبلغ", "الوصف"], [None, None, 1000, "حوالة"], [None, None, 2000, "ايداع"]]
        await _drop(client, case_id, None, deposits, tab="Bank Deposits")

        response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})

        assert response.json()["confirmed"] == 1
        summary = await _summary(client, case_id)
        assert summary["unassigned"] == []
        assert _slot(summary, "BANK_STATEMENT")["invoice_count"] == 2


@pytest.mark.asyncio
class TestTheAuditorSettlesIt:
    async def test_as_the_card_it_was_dropped_on_with_a_reason(self, client, case_id):
        await _drop(client, case_id, "PURCHASE_REGISTER", CUSTOMER_HEADED)
        (sheet,) = (await _summary(client, case_id))["unassigned"]
        url = f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}"

        refused = await client.patch(url, json={"document_kind": "PURCHASE_REGISTER"})
        assert refused.status_code == 409, "the columns still argue, so the auditor says why"

        accepted = await client.patch(
            url,
            json={
                "document_kind": "PURCHASE_REGISTER",
                "override_reason": "The export heads the supplier column 'customer name'.",
            },
        )
        assert accepted.status_code == 200, accepted.text
        summary = await _summary(client, case_id)
        assert summary["unassigned"] == []
        (filed,) = _slot(summary, "PURCHASE_REGISTER")["sheets"]
        assert filed["override_reason"].startswith("The export heads")

    async def test_or_as_what_it_reads_as_without_one(self, client, case_id):
        await _drop(client, case_id, "PURCHASE_REGISTER", CUSTOMER_HEADED)
        (sheet,) = (await _summary(client, case_id))["unassigned"]

        response = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "SALES_REGISTER"},
        )

        assert response.status_code == 200, response.text
        assert len(_slot(await _summary(client, case_id), "SALES_REGISTER")["sheets"]) == 1
