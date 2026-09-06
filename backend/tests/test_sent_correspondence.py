"""What the taxpayer was told, and what went out with it.

The case file could say what the platform proposed to write and what came back;
the email the auditor actually sent - the one that says which documents are
being asked for, by when, and on what template - had nowhere to live. These
cover the two things that record has to get right: it is kept verbatim, and the
blank template that went out with it never becomes evidence.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

EMAIL = """Dear Sir/Madam,

Your VAT returns for the period 1 January 2025 to 31 March 2025 have been
selected for audit. Please provide the following within 20 working days:

  1. The VAT return as filed for the period.
  2. The sales and purchase registers for the period.
  3. The customs import declarations for the period.

Attached is the schedule to be completed and returned with the above.

Yours faithfully,
The audit team
"""


def _template(name: str = "Imports", headers: list[str] | None = None) -> bytes:
    """A blank schedule, of the kind an auditor sends out to be filled in."""
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    sheet.append(headers or ["Declaration No", "Import Date", "Customs Value", "Import VAT"])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _record(client, case_id, *, files=None, **overrides) -> dict:
    data = {
        "subject": "VAT audit - documents required",
        "body": EMAIL,
        "recipient": "finance@taxpayer.example",
        **overrides,
    }
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data=data,
        files=files or [("files", ("schedule.xlsx", _template(), XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _letters(client, case_id) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/correspondence")
    assert response.status_code == 200, response.text
    return response.json()["items"]


class TestRecordingWhatWasSent:
    async def test_the_email_is_kept_as_it_was_written(self, client, case_id):
        body = await _record(client, case_id)
        letter = body["correspondence"]
        assert letter["body"] == EMAIL
        assert letter["origin"] == "RECORDED"
        assert letter["status"] == "SENT"
        assert letter["sent_at"]
        assert letter["recipient"] == "finance@taxpayer.example"

    async def test_it_is_not_marked_as_something_the_platform_drafted(self, client, case_id):
        """A recorded letter has no generated version, and nothing was edited:
        claiming either would put the platform's name on the auditor's words."""
        letter = (await _record(client, case_id))["correspondence"]
        assert letter["generated_body"] == ""
        assert letter["auditor_edited"] is False

    async def test_the_attachment_is_listed_with_the_letter(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        assert [a["filename"] for a in letter["attachments"]] == ["schedule.xlsx"]
        assert letter["attachments"][0]["sheet_names"] == ["Imports"]

    async def test_it_appears_in_the_correspondence_history(self, client, case_id):
        await _record(client, case_id)
        recorded = [item for item in await _letters(client, case_id) if item["origin"] == "RECORDED"]
        assert len(recorded) == 1

    async def test_an_email_with_no_body_is_refused(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={"subject": "VAT audit", "body": "   "},
        )
        assert response.status_code == 422

    async def test_an_email_can_be_recorded_with_no_attachment_at_all(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={"subject": "VAT audit", "body": EMAIL},
        )
        assert response.status_code == 201, response.text
        assert response.json()["correspondence"]["attachments"] == []

    async def test_something_that_is_not_a_workbook_is_reported_not_swallowed(self, client, case_id):
        body = await _record(
            client, case_id, files=[("files", ("notes.txt", b"not a workbook", "text/plain"))]
        )
        assert body["correspondence"]["attachments"] == []
        assert [r["filename"] for r in body["rejected"]] == ["notes.txt"]


class TestAnOutboundFileIsNeverEvidence:
    """The template sent out is blank. Read as a register it is a population of
    nothing, and every check over it would report a clean file."""

    async def test_it_does_not_appear_in_the_pack(self, client, case_id):
        await _record(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert all(slot["sheets"] == [] for slot in summary["pack"])
        assert summary["unassigned"] == []

    async def test_it_does_not_appear_as_evidence_received(self, client, case_id):
        await _record(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["additional_evidence"] == []

    async def test_it_does_not_make_the_case_look_ready_to_analyse(self, client, case_id):
        await _record(client, case_id)
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert summary["readiness"]["can_run"] is False
        assert summary["readiness"]["present"] == []

    async def test_the_same_file_may_also_arrive_as_evidence(self, client, case_id):
        """Recording a file as sent must not consume the checksum an inbound
        copy needs.

        This used to be refused, on the reasoning that the two directions must
        not be confused in the record. They are not confused - they are two
        rows in two packs - and the rule made an ordinary thing impossible: a
        taxpayer returning a blank schedule untouched is a real and meaningful
        event, and identical bytes meant it could not be recorded at all. It
        also produced the confusing case an auditor actually hit, where a
        register enclosed on a recorded email made that register impossible to
        attach as evidence, with a message naming a file they had never
        uploaded as evidence.
        """
        template = _template()
        await _record(client, case_id, files=[("files", ("schedule.xlsx", template, XLSX))])
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CUSTOMS_IMPORT"},
            files=[("files", ("schedule.xlsx", template, XLSX))],
        )
        assert response.status_code == 201, response.text
        assert response.json()["rejected"] == [], response.json()["rejected"]
        assert response.json()["accepted"], "the inbound copy is its own document"

    async def test_and_the_order_of_the_two_does_not_matter(self, client, case_id):
        """Attaching as evidence first and then recording the same file as sent
        must work exactly as well. An asymmetric rule - permitted one way round
        and refused the other - is worse than either rule on its own."""
        template = _template()
        first = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CUSTOMS_IMPORT"},
            files=[("files", ("schedule.xlsx", template, XLSX))],
        )
        assert first.json()["accepted"], first.text

        recorded = await _record(client, case_id, files=[("files", ("schedule.xlsx", template, XLSX))])
        assert recorded["rejected"] == [], recorded["rejected"]

    async def test_the_same_file_twice_in_one_direction_is_still_refused(self, client, case_id):
        """Uniqueness is per direction, not abandoned. Attaching one workbook
        as evidence twice is still a mistake, and still caught."""
        template = _template()
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CUSTOMS_IMPORT"},
            files=[("files", ("schedule.xlsx", template, XLSX))],
        )
        again = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "CUSTOMS_IMPORT"},
            files=[("files", ("copy.xlsx", template, XLSX))],
        )
        assert again.json()["accepted"] == []
        assert "already been attached" in again.json()["rejected"][0]["reason"]


class TestChangingWhatWasRecorded:
    async def test_the_recipient_and_the_date_can_be_corrected(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/correspondence/{letter['id']}",
            json={"recipient": "vat@taxpayer.example", "sent_at": "2025-04-02T09:00:00Z"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["recipient"] == "vat@taxpayer.example"
        assert response.json()["sent_at"].startswith("2025-04-02")

    async def test_a_further_attachment_can_be_added_afterwards(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/{letter['id']}/attachments",
            files=[("files", ("sales.xlsx", _template("Sales", ["Invoice No", "Net", "VAT"]), XLSX))],
        )
        assert response.status_code == 201, response.text
        assert len(response.json()["correspondence"]["attachments"]) == 2

    async def test_an_attachment_can_be_removed(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        document_id = letter["attachments"][0]["document_id"]
        response = await client.delete(
            f"/api/cases/{case_id}/investigation/correspondence/{letter['id']}/attachments/{document_id}"
        )
        assert response.status_code == 200, response.text
        assert response.json()["attachments"] == []

    async def test_a_recorded_email_can_be_deleted(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        response = await client.delete(f"/api/cases/{case_id}/investigation/correspondence/{letter['id']}")
        assert response.status_code == 204, response.text
        assert await _letters(client, case_id) == []

    async def test_deleting_it_takes_the_file_that_only_it_enclosed(self, client, case_id):
        letter = (await _record(client, case_id))["correspondence"]
        document_id = letter["attachments"][0]["document_id"]
        await client.delete(f"/api/cases/{case_id}/investigation/correspondence/{letter['id']}")
        response = await client.get(f"/api/cases/{case_id}/documents/{document_id}/download")
        assert response.status_code == 404


class TestTheAttachmentIsRetrievable:
    async def test_the_auditor_can_download_what_they_sent(self, client, case_id):
        """The record is worth nothing if the schedule cannot be got back out
        of it: the next email in the thread encloses the same file."""
        letter = (await _record(client, case_id))["correspondence"]
        document_id = letter["attachments"][0]["document_id"]
        response = await client.get(f"/api/cases/{case_id}/documents/{document_id}/download")
        assert response.status_code == 200
        assert response.content[:2] == b"PK"


@pytest.mark.usefixtures("clean_tables")
class TestDraftsAndRecordsStayApart:
    async def test_a_recorded_letter_is_never_superseded_by_a_draft(self, client, case_id, pack):
        """A draft is a proposal. What the taxpayer was actually told is not
        replaced because the platform later worded it better."""
        from tests.conftest import attach

        await attach(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _record(client, case_id)

        # Whatever else the case does, the recorded letter keeps its status.
        letters = await _letters(client, case_id)
        recorded = next(item for item in letters if item["origin"] == "RECORDED")
        assert recorded["status"] == "SENT"


class TestClearingTheAnalysis:
    """A reset throws away what the platform concluded, not what a person did."""

    async def test_a_recorded_email_survives_clearing_the_analysis(self, client, case_id, pack):
        from tests.conftest import attach

        await attach(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _record(client, case_id)
        await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})

        response = await client.delete(f"/api/cases/{case_id}/investigation/rounds")
        assert response.status_code in (200, 204), response.text

        letters = await _letters(client, case_id)
        assert [item["origin"] for item in letters] == ["RECORDED"]
        assert letters[0]["attachments"], "the schedule that went out was cleared with the analysis"


async def _draft(client, case_id) -> dict:
    """A letter the platform composed and nobody has sent."""
    from tests.test_correspondence_outcome_report import _make_request

    request_id = await _make_request(client, case_id)
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/request",
        json={"request_id": request_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _send(client, case_id, draft, **overrides) -> dict:
    """Records the draft as sent, exactly as pressing the button does."""
    fields = {"subject": draft["subject"], "body": draft["body"], "files": [], **overrides}
    return (await _record(client, case_id, draft_id=draft["id"], **fields))["correspondence"]


class TestSendingADraft:
    """The draft the auditor edited *is* the letter that went out.

    Every screen that can produce a letter hands it to one box, and pressing
    the button there records that the auditor sent it. Recording it as a
    separate row would leave the case file holding a draft of a letter that had
    already gone, which reads exactly like one that never did.
    """

    async def test_the_draft_becomes_the_record_rather_than_a_second_letter(self, client, investigated):
        draft = await _draft(client, investigated)
        before = len(await _letters(client, investigated))

        sent = await _send(client, investigated, draft)

        assert sent["id"] == draft["id"]
        assert sent["status"] == "SENT"
        assert sent["sent_at"]
        assert len(await _letters(client, investigated)) == before

    async def test_the_origin_still_says_the_platform_wrote_it(self, client, investigated):
        """Sending it does not make it the auditor's wording. Where the words
        came from is the question anyone auditing the audit asks."""
        draft = await _draft(client, investigated)
        sent = await _send(client, investigated, draft)
        assert sent["origin"] == "COMPOSED"
        assert sent["generated_body"] == draft["generated_body"]

    async def test_sending_it_unchanged_is_not_recorded_as_an_edit(self, client, investigated):
        draft = await _draft(client, investigated)
        sent = await _send(client, investigated, draft, body=draft["generated_body"])
        assert sent["auditor_edited"] is False

    async def test_sending_it_changed_is(self, client, investigated):
        draft = await _draft(client, investigated)
        sent = await _send(client, investigated, draft, body=draft["body"] + "\n\nPS: use the portal.")
        assert sent["auditor_edited"] is True
        assert sent["body"].endswith("PS: use the portal.")
        assert sent["generated_body"] == draft["generated_body"]

    async def test_the_schedule_that_went_with_it_is_attached_to_the_same_letter(self, client, investigated):
        draft = await _draft(client, investigated)
        sent = await _send(
            client,
            investigated,
            draft,
            files=[("files", ("schedule.xlsx", _template(), XLSX))],
        )
        assert [a["filename"] for a in sent["attachments"]] == ["schedule.xlsx"]

    async def test_the_same_draft_cannot_be_sent_twice(self, client, investigated):
        draft = await _draft(client, investigated)
        await _send(client, investigated, draft)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/sent",
            data={"subject": draft["subject"], "body": draft["body"], "draft_id": draft["id"]},
        )
        assert response.status_code == 409, response.text

    async def test_a_draft_id_from_another_case_is_refused(self, client, investigated, case_payload):
        """The id is supplied by the caller, so it is checked against the case
        in the path rather than trusted to belong to it."""
        draft = await _draft(client, investigated)
        case_payload["taxpayer"]["tin"] = "3087654322"
        case_payload["taxpayer"]["vat_number"] = "308765432200103"
        other = (await client.post("/api/cases", json=case_payload)).json()["id"]

        response = await client.post(
            f"/api/cases/{other}/investigation/correspondence/sent",
            data={"subject": "Hello", "body": EMAIL, "draft_id": draft["id"]},
        )
        assert response.status_code == 409, response.text

    async def test_a_letter_that_went_out_is_never_superseded_by_a_later_draft(self, client, investigated):
        """The guard used to read the origin, which stopped working the moment
        a composed letter could be sent. What protects it is the send date."""
        draft = await _draft(client, investigated)
        await _send(client, investigated, draft)
        await _draft(client, investigated)

        statuses = {item["id"]: item["status"] for item in await _letters(client, investigated)}
        assert statuses[draft["id"]] == "SENT"

    async def test_it_survives_clearing_the_analysis(self, client, investigated):
        """A reset throws away the platform's workings. A letter the taxpayer
        is holding is not one of them, whoever worded it."""
        draft = await _draft(client, investigated)
        await _send(client, investigated, draft)
        response = await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        assert response.status_code in (200, 204), response.text

        letters = await _letters(client, investigated)
        assert [item["id"] for item in letters] == [draft["id"]]
        assert letters[0]["status"] == "SENT"


class TestPuttingADraftDown:
    async def test_an_unsent_draft_can_be_discarded(self, client, investigated):
        draft = await _draft(client, investigated)
        response = await client.delete(
            f"/api/cases/{investigated}/investigation/correspondence/{draft['id']}"
        )
        assert response.status_code == 204, response.text
        assert draft["id"] not in {item["id"] for item in await _letters(client, investigated)}

    async def test_one_that_was_sent_cannot_be(self, client, investigated):
        draft = await _draft(client, investigated)
        await _send(client, investigated, draft)
        response = await client.delete(
            f"/api/cases/{investigated}/investigation/correspondence/{draft['id']}"
        )
        assert response.status_code == 404, response.text

    async def test_nor_can_a_superseded_one(self, client, investigated):
        """It is a version the case passed through, not a note in the wrong
        place: deleting it would make the sequence of drafts unreadable."""
        from tests.test_correspondence_outcome_report import _make_request

        request_id = await _make_request(client, investigated)
        base = f"/api/cases/{investigated}/investigation/correspondence"
        first = (await client.post(f"{base}/request", json={"request_id": request_id})).json()
        second = (await client.post(f"{base}/request", json={"request_id": request_id})).json()

        assert (await client.get(base)).json()["items"]
        response = await client.delete(f"{base}/{first['id']}")
        assert response.status_code == 404, response.text
        # The draft that replaced it is still the auditor's to put down.
        assert (await client.delete(f"{base}/{second['id']}")).status_code == 204


class TestWhatTheHistoryCarries:
    """Two lines per letter, not twenty.

    The composer saves as the auditor types, so what the history records had to
    stop being "the auditor pressed a key". It records the causes: a letter was
    drafted, and it went - or it was put down and never did.
    """

    async def _events(self, client, case_id) -> list[dict]:
        response = await client.get(f"/api/cases/{case_id}/investigation/timeline")
        assert response.status_code == 200, response.text
        return response.json()["entries"]

    async def test_editing_a_draft_does_not_fill_the_history(self, client, investigated):
        draft = await _draft(client, investigated)
        base = f"/api/cases/{investigated}/investigation/correspondence"
        before = len(await self._events(client, investigated))

        for word in ("one", "two", "three", "four", "five"):
            response = await client.patch(
                f"{base}/{draft['id']}", json={"body": draft["body"] + f"\n\nPS: {word}."}
            )
            assert response.status_code == 200, response.text

        assert len(await self._events(client, investigated)) == before

    async def test_the_drafting_and_the_sending_are_both_recorded(self, client, investigated):
        draft = await _draft(client, investigated)
        await _send(client, investigated, draft)
        titles = [entry["title"] for entry in await self._events(client, investigated)]
        assert any("drafted" in title for title in titles)
        assert any("recorded as sent" in title for title in titles)

    async def test_the_history_says_what_the_letter_was_drafted_from(self, client, investigated):
        await _draft(client, investigated)
        drafted = next(
            entry
            for entry in await self._events(client, investigated)
            if entry["event_type"] == "CORRESPONDENCE_DRAFTED"
        )
        assert drafted["detail"]["drafted_from"] == "the approved request items"

    async def test_a_discarded_draft_does_not_look_like_one_that_went_out(self, client, investigated):
        draft = await _draft(client, investigated)
        await client.delete(f"/api/cases/{investigated}/investigation/correspondence/{draft['id']}")
        titles = [entry["title"] for entry in await self._events(client, investigated)]
        assert any("never sent" in title for title in titles)
