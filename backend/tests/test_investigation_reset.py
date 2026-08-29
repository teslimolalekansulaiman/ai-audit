"""Clearing a case's analysis, and the line between analysis and evidence.

A reset exists so a case can be investigated again from scratch. What makes it
safe is precisely what it will not touch: the documents the taxpayer supplied,
which sheet each was taken to be, and the record of who moved the case where.
Those are evidence and audit trail; the rounds and everything drawn from them
are conclusions, and conclusions are the only thing a reset is entitled to
discard.
"""

import pytest


def _files(name: str, data: bytes):
    return {"files": (name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=_files(name, data),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _run_round(client, case_id, trigger="INITIAL"):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/rounds", json={"trigger": trigger}
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
async def investigated(client, case_id, pack):
    """A case with the pack attached and one round run over it."""
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    await _run_round(client, case_id)
    return case_id


class TestWhatIsCleared:
    async def test_the_rounds_are_gone(self, client, investigated):
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        body = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()

        assert body["rounds"] == []

    async def test_it_reports_what_it_discarded(self, client, investigated):
        """A reset that removed nothing should say so rather than imply it worked."""
        body = (await client.delete(f"/api/cases/{investigated}/investigation/rounds")).json()

        assert body["rounds"] >= 1

    async def test_the_flags_and_their_findings_go_with_them(self, client, investigated):
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()

        assert flags.get("flags", []) == []

    async def test_clearing_twice_is_not_an_error(self, client, investigated):
        """The second one has nothing to do, which is a state, not a failure."""
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        second = await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        assert second.status_code == 200
        assert second.json()["rounds"] == 0


class TestWhatIsKept:
    async def test_the_attached_documents_survive(self, client, investigated):
        """Otherwise a reset means re-assembling the pack to re-run it."""
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        body = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()
        attached = sum(len(slot["sheets"]) for slot in body["pack"])

        assert attached == 3

    async def test_the_sheets_keep_what_they_were_taken_to_be(self, client, investigated):
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        body = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()
        kinds = {slot["document_kind"] for slot in body["pack"] if slot["sheets"]}

        assert {"VAT_RETURN", "SALES_REGISTER", "PURCHASE_REGISTER"} <= kinds

    async def test_the_status_history_is_not_rewritten(self, client, investigated):
        """A reset is a thing that happened to the case, not an undo of the case."""
        before = (await client.get(f"/api/cases/{investigated}/status-history")).json()
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        after = (await client.get(f"/api/cases/{investigated}/status-history")).json()

        assert len(after) >= len(before)

    async def test_the_reset_is_itself_recorded(self, client, investigated):
        """Round numbering restarts; something has to explain why."""
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")

        events = (await client.get(f"/api/cases/{investigated}/status-history")).json()
        notes = " ".join(str(event.get("note", "")) for event in events)

        assert "cleared" in notes.lower()


class TestRunningAgainAfterwards:
    async def test_a_new_round_starts_from_one(self, client, investigated):
        """The round limit is part of what a reset clears; otherwise it is spent."""
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        await _run_round(client, investigated)

        body = (await client.get(f"/api/cases/{investigated}/investigation/summary")).json()

        assert len(body["rounds"]) == 1

    async def test_it_does_not_need_the_pack_re_uploaded(self, client, investigated):
        """The whole point: the evidence stayed, so the analysis can be redone."""
        await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        result = await _run_round(client, investigated)

        assert result["round_number"] == 1


class TestAnUnknownCase:
    async def test_it_is_a_404_rather_than_a_silent_success(self, client):
        response = await client.delete(
            "/api/cases/00000000-0000-0000-0000-000000000000/investigation/rounds"
        )

        assert response.status_code == 404
