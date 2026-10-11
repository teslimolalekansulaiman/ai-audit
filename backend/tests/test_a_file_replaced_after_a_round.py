"""An updated file after a round: what the next round reads, and what the last one keeps.

A taxpayer sends a corrected register after the first round. There were two
ways to put it on the case, and both were wrong. Attached beside the first, it
was read into one population with it, so every invoice counted twice. Taking
the first off failed outright once a round had read it: the delete took the
round's pinned copy with it, the database refused, and the auditor got an error.

So a file can now be replaced, and taken off after a round, by one rule: a file
a round read is kept for that round and leaves the current data, and a file no
round read is deleted. These tests hold both halves - what the next round reads,
and that every screen of the earlier round still shows what it read.

Every workbook here is generated: the demo pack, and a copy of its register
with one invoice added.
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest

from app.demo.pack import generate_pack

from .conftest import XLSX

pytestmark = pytest.mark.anyio

#: The invoice the updated register adds, and its figures.
_ADDED = ("SI-2025-99999", Decimal("1000.00"), Decimal("150.00"))


def _with_one_more_invoice(register: bytes) -> bytes:
    """The same register, sent again with one invoice it did not list before."""
    book = openpyxl.load_workbook(BytesIO(register))
    sheet = book.worksheets[0]
    total_row = sheet.max_row
    template = [cell.value for cell in sheet[total_row - 1]]
    sheet.insert_rows(total_row)
    reference, net, vat = _ADDED
    for column, value in enumerate(
        [
            reference,
            template[1],
            template[2],
            template[3],
            template[4],
            float(net),
            float(vat),
            float(net + vat),
        ],
        start=1,
    ):
        sheet.cell(row=total_row, column=column, value=value)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _upload(client, case_id, kind, name, data) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert not body["rejected"], body["rejected"]
    return body


async def _replace(client, case_id, document_id, name, data):
    return await client.post(
        f"/api/cases/{case_id}/investigation/documents/{document_id}/replace",
        files={"file": (name, data, XLSX)},
    )


async def _round(client, case_id, trigger="INITIAL") -> None:
    response = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": trigger})
    assert response.status_code == 201, response.text


async def _summary(client, case_id) -> dict:
    return (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()


def _sales(summary: dict) -> dict:
    return next(slot for slot in summary["pack"] if slot["document_kind"] == "SALES_REGISTER")


async def _validation(client, case_id, round_number) -> dict:
    response = await client.get(
        f"/api/cases/{case_id}/investigation/validation", params={"round": round_number}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _reconciliation(client, case_id, round_number) -> dict:
    response = await client.get(
        f"/api/cases/{case_id}/investigation/reconciliation", params={"round": round_number}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _records(validation: dict) -> dict[str, int]:
    return {section["key"]: section["records_analysed"] for section in validation["sections"]}


def _pictures(reconciliation: dict) -> list:
    """Every figure the reconciliation screen draws, side by side."""
    return [(side["side"], side["triangles"], side["splits"]) for side in reconciliation["sides"]]


@pytest.fixture
async def after_round_one(client, case_id, pack):
    """The pack attached and one round run over it."""
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    sales = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    await _round(client, case_id)
    return case_id, sales["accepted"][0]["id"]


class TestReplacingAFileARoundRead:
    async def test_the_update_takes_the_place_of_the_first(self, client, after_round_one, pack):
        case_id, sales_id = after_round_one
        before = _sales(await _summary(client, case_id))

        response = await _replace(
            client, case_id, sales_id, "sales-v2.xlsx", _with_one_more_invoice(pack.sales_register)
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["replaced"] == "sales.xlsx"
        assert body["kept_for_rounds"] == [1]
        assert "Round 1 read sales.xlsx" in body["message"]
        assert "the next round reads sales-v2.xlsx" in body["message"]

        after = _sales(await _summary(client, case_id))
        assert [sheet["filename"] for sheet in after["sheets"]] == ["sales-v2.xlsx"]
        # One population of the new file - not both files read together.
        assert after["invoice_count"] == before["invoice_count"] + 1
        assert Decimal(after["total_vat"]) == Decimal(before["total_vat"]) + _ADDED[2]
        assert after["sheets"][0]["replaces"] == ["sales.xlsx"]
        # Filed as what the first one was, as a drop on its card would be.
        assert after["sheets"][0]["confirmed"]

    async def test_the_first_file_is_kept_and_listed_for_the_round_that_read_it(
        self, client, after_round_one, pack
    ):
        case_id, sales_id = after_round_one
        await _replace(
            client, case_id, sales_id, "sales-v2.xlsx", _with_one_more_invoice(pack.sales_register)
        )

        earlier = (await _summary(client, case_id))["earlier_versions"]
        assert [(e["filename"], e["replaced_by"], e["read_by_rounds"]) for e in earlier] == [
            ("sales.xlsx", "sales-v2.xlsx", [1])
        ]
        assert earlier[0]["read_as"] == ["Sales Register"]
        # Still on the case, and still openable.
        preview = await client.get(f"/api/cases/{case_id}/documents/{earlier[0]['document_id']}/preview")
        assert preview.status_code == 200, preview.text

    async def test_round_one_still_shows_what_it_read(self, client, after_round_one, pack):
        case_id, sales_id = after_round_one
        validation_before = await _validation(client, case_id, 1)
        reconciliation_before = await _reconciliation(client, case_id, 1)

        await _replace(
            client, case_id, sales_id, "sales-v2.xlsx", _with_one_more_invoice(pack.sales_register)
        )
        await _round(client, case_id, "ENHANCED")

        validation_after = await _validation(client, case_id, 1)
        assert validation_after["totals"] == validation_before["totals"]
        assert _records(validation_after) == _records(validation_before)
        assert _pictures(await _reconciliation(client, case_id, 1)) == _pictures(reconciliation_before)

    async def test_the_next_round_reads_the_update_alone(self, client, after_round_one, pack):
        case_id, sales_id = after_round_one
        first = _records(await _validation(client, case_id, 1))

        await _replace(
            client, case_id, sales_id, "sales-v2.xlsx", _with_one_more_invoice(pack.sales_register)
        )
        await _round(client, case_id, "ENHANCED")

        second = _records(await _validation(client, case_id, 2))
        sales_sections = [key for key in first if key in second and second[key] != first[key]]
        assert sales_sections, "no section of round 2 read a different population from round 1"
        assert all(second[key] == first[key] + 1 for key in sales_sections)

    async def test_an_identical_file_is_not_a_replacement(self, client, after_round_one, pack):
        case_id, sales_id = after_round_one
        response = await _replace(client, case_id, sales_id, "sales-again.xlsx", pack.sales_register)
        assert response.status_code == 409
        assert "nothing to replace" in response.json()["detail"]

    async def test_a_file_already_out_of_the_current_data_cannot_be_replaced_again(
        self, client, after_round_one, pack
    ):
        case_id, sales_id = after_round_one
        updated = _with_one_more_invoice(pack.sales_register)
        assert (await _replace(client, case_id, sales_id, "sales-v2.xlsx", updated)).status_code == 201

        again = await _replace(client, case_id, sales_id, "sales-v3.xlsx", generate_pack().sales_register)
        assert again.status_code == 409
        assert "already out of the current data" in again.json()["detail"]

    async def test_what_the_update_replaced_is_in_the_history(self, client, after_round_one, pack):
        case_id, sales_id = after_round_one
        await _replace(
            client, case_id, sales_id, "sales-v2.xlsx", _with_one_more_invoice(pack.sales_register)
        )

        timeline = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()
        titles = [entry["title"] for entry in timeline["entries"]]
        assert "sales-v2.xlsx attached in place of sales.xlsx" in titles
        assert "sales.xlsx replaced by sales-v2.xlsx, kept for the rounds that read it" in titles


class TestReplacingAFileNoRoundRead:
    async def test_nothing_is_left_behind(self, client, case_id, pack):
        sales = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        response = await _replace(
            client,
            case_id,
            sales["accepted"][0]["id"],
            "sales-v2.xlsx",
            _with_one_more_invoice(pack.sales_register),
        )
        assert response.status_code == 201, response.text
        assert response.json()["kept_for_rounds"] == []
        assert response.json()["message"] == "sales-v2.xlsx replaces sales.xlsx."

        summary = await _summary(client, case_id)
        assert [sheet["filename"] for sheet in _sales(summary)["sheets"]] == ["sales-v2.xlsx"]
        assert summary["earlier_versions"] == []


class TestTakingAFileOffAfterARound:
    async def test_it_is_withdrawn_rather_than_refused(self, client, after_round_one):
        case_id, sales_id = after_round_one
        before = await _validation(client, case_id, 1)

        response = await client.delete(f"/api/cases/{case_id}/investigation/documents/{sales_id}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["kept_for_rounds"] == [1]
        assert body["message"] == (
            "sales.xlsx is out of the current data. Round 1 read it, so it is kept for that round "
            "and nothing it shows changes. The next round runs without it."
        )

        summary = await _summary(client, case_id)
        assert _sales(summary)["sheets"] == []
        assert [(e["filename"], e["replaced_by"]) for e in summary["earlier_versions"]] == [
            ("sales.xlsx", "")
        ]

        after = await _validation(client, case_id, 1)
        assert after["totals"] == before["totals"]
        assert _records(after) == _records(before)

    async def test_a_file_read_as_the_second_of_two_is_kept_too(self, client, case_id, pack):
        """A population over two files is filed under the first. The second was
        read just as much, and is kept for the round as surely."""
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", pack.sales_register)
        second = await _upload(client, case_id, "SALES_REGISTER", "q2.xlsx", generate_pack().sales_register)
        await _round(client, case_id)

        response = await client.delete(
            f"/api/cases/{case_id}/investigation/documents/{second['accepted'][0]['id']}"
        )
        assert response.status_code == 200, response.text
        assert response.json()["kept_for_rounds"] == [1]

    async def test_it_cannot_be_taken_off_twice(self, client, after_round_one):
        case_id, sales_id = after_round_one
        assert (
            await client.delete(f"/api/cases/{case_id}/investigation/documents/{sales_id}")
        ).status_code == 200
        again = await client.delete(f"/api/cases/{case_id}/investigation/documents/{sales_id}")
        assert again.status_code == 409

    async def test_the_case_document_route_takes_it_off_the_same_way(self, client, after_round_one):
        case_id, sales_id = after_round_one
        response = await client.delete(f"/api/cases/{case_id}/documents/{sales_id}")
        assert response.status_code == 204, response.text
        summary = await _summary(client, case_id)
        assert _sales(summary)["sheets"] == []
        assert [e["filename"] for e in summary["earlier_versions"]] == ["sales.xlsx"]
        listed = (await client.get(f"/api/cases/{case_id}/documents")).json()
        assert "sales.xlsx" not in [document["filename"] for document in listed]


class TestTakingAFileOffBeforeAnyRound:
    async def test_it_is_deleted(self, client, case_id, pack):
        sales = await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        document_id = sales["accepted"][0]["id"]

        response = await client.delete(f"/api/cases/{case_id}/investigation/documents/{document_id}")
        assert response.status_code == 200, response.text
        assert response.json()["kept_for_rounds"] == []

        assert (await _summary(client, case_id))["earlier_versions"] == []
        preview = await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")
        assert preview.status_code == 404


class TestWhatWasAskedFor:
    """A replacement answers what the first file answered; a withdrawal answers nothing."""

    @pytest.fixture
    async def answered(self, client, case_id, pack):
        """A request sent after round 1, answered with half of what it asked for."""
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        await _round(client, case_id)

        evidence = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        wanted = next(r for r in evidence["recommendations"] if r["document_kind"] == "SALES_INVOICE")
        await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{wanted['id']}", json={"status": "APPROVED"}
        )
        created = await client.post(
            f"/api/cases/{case_id}/investigation/requests",
            json={"recommendation_ids": [wanted["id"]], "notes": ""},
        )
        assert created.status_code == 201, created.text
        request = created.json()
        await client.patch(
            f"/api/cases/{case_id}/investigation/requests/{request['id']}", json={"status": "SENT"}
        )

        item = request["items"][0]
        asked = item["transaction_refs"]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": item["document_kind"], "request_item_id": item["id"]},
            files=[("files", ("half.xlsx", _invoices(asked[: len(asked) // 2]), XLSX))],
        )
        assert response.status_code == 201, response.text
        await _round(client, case_id, "ENHANCED")
        return case_id, item, asked, response.json()["accepted"][0]["id"]

    async def _item(self, client, case_id, item_id) -> dict:
        evidence = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        return next(i for r in evidence["requests"] for i in r["items"] if i["id"] == item_id)

    async def test_the_replacement_answers_in_its_place(self, client, answered):
        case_id, item, asked, half_id = answered
        response = await _replace(client, case_id, half_id, "all.xlsx", _invoices(asked))
        assert response.status_code == 201, response.text

        now = await self._item(client, case_id, item["id"])
        assert now["received_documents"] == ["all.xlsx"]
        assert now["response_state"] != "NOT_RECEIVED"

        timeline = (await client.get(f"/api/cases/{case_id}/investigation/timeline")).json()
        received = [e for e in timeline["entries"] if e["title"] == "Evidence received: all.xlsx"]
        assert [e["detail"]["request_item_id"] for e in received] == [item["id"]]

    async def test_a_withdrawn_answer_leaves_the_item_unanswered(self, client, answered):
        case_id, item, _, half_id = answered
        assert (await self._item(client, case_id, item["id"]))["received_documents"] == ["half.xlsx"]

        response = await client.delete(f"/api/cases/{case_id}/investigation/documents/{half_id}")
        assert response.status_code == 200, response.text
        assert response.json()["kept_for_rounds"] == [2]

        now = await self._item(client, case_id, item["id"])
        assert now["received_documents"] == []


def _invoices(references: list[str]) -> bytes:
    """A sales-invoice workbook covering exactly the references named."""
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Sales Invoices"
    page.append(["Invoice Number", "Amount Excl. VAT", "Tax Treatment", "Evidence Reference"])
    for index, reference in enumerate(references):
        page.append([reference, 1000 + index, "STANDARD", f"EV-{index}"])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class TestWhatTheAuditorIsTold:
    """The sentence names the rounds that keep the file, in agreement with how many."""

    def test_one_round(self):
        from app.investigation.superseding import kept_message

        assert kept_message("a.xlsx", (1,), replacement="b.xlsx") == (
            "b.xlsx replaces a.xlsx. Round 1 read a.xlsx and still shows it as it was; "
            "the next round reads b.xlsx."
        )

    def test_several_rounds(self):
        from app.investigation.superseding import kept_message

        assert kept_message("a.xlsx", (1, 2), replacement="b.xlsx") == (
            "b.xlsx replaces a.xlsx. Rounds 1 and 2 read a.xlsx and still show it as it was; "
            "the next round reads b.xlsx."
        )
        assert kept_message("a.xlsx", (1, 2, 3)) == (
            "a.xlsx is out of the current data. Rounds 1, 2 and 3 read it, so it is kept for those "
            "rounds and nothing they show changes. The next round runs without it."
        )

    def test_no_round(self):
        from app.investigation.superseding import kept_message

        assert kept_message("a.xlsx", ()) == "a.xlsx was removed."
        assert kept_message("a.xlsx", (), replacement="b.xlsx") == "b.xlsx replaces a.xlsx."
