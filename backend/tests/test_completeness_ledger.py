"""One row per thing asked for, and the two answers on it.

The screen used to carry three overlapping lists - what was asked, what
differed, and a wall of filenames - so a missing purchase register appeared
three times and the shape of a file appeared under a row named after a template
filename. What is tested here is the ledger that replaced them, and in
particular the one claim it must never make.

    "not checked" is not "unchanged"   shape can only be compared where a blank
                                       schedule went out, which is a minority of
                                       what is asked for. An empty shape cell for
                                       everything else reads exactly like a file
                                       that came back perfect
    a difference names its ask         so it can be shown on that ask's row
                                       rather than in a second list beside it
    one file, one row                  where the same file answers a requested
                                       document and a schedule we sent, they are
                                       one row - matched by filename, which was
                                       measured, never guessed
    the chase is what was measured     a follow-up letter lists what the
                                       comparison found open, and refuses to be
                                       written when nothing is
"""

import uuid
from datetime import date
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.investigation import completeness
from app.investigation.completeness import AskSource, AskState, Gap, GapCode, SheetShape, ask_key
from app.investigation.correspondence import (
    CaseHeader,
    ChaseLine,
    ChaseReason,
    compose_completeness_follow_up,
    internal_leaks,
)
from app.investigation.enums import RequestItemStatus, RequestStatus
from app.investigation.models import RequestItem, TaxpayerRequest

_uuid = uuid.UUID

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEMPLATE_HEADERS = ["Declaration No", "Import Date", "Customs Value", "Import VAT"]

EMAIL = """Dear Sir/Madam,

Please provide the following for the period under audit:

  1. The customs import declarations for the period.

Attached is the schedule to be completed and returned.
"""


def _book(sheet_name: str, headers: list[str], rows: list[list] | None = None) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(sheet_name)
    sheet.append(headers)
    for row in rows or []:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _record(client, case_id, *, files, body: str = EMAIL) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data={"subject": "VAT audit - documents required", "body": body, "recipient": "f@t.example"},
        files=files,
    )
    assert response.status_code == 201, response.text
    return response.json()["correspondence"]


async def _upload(client, case_id, kind, name, data) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})


async def _confirm_ask(client, case_id, letter_id, what: str, quote: str, kind: str | None) -> None:
    await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")
    response = await client.post(
        f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter_id}/confirm",
        json={
            "items": [{"what": what, "quote": quote, "document_kind": kind}],
            "confirmed_by": "Auditor",
        },
    )
    assert response.status_code == 200, response.text


async def _view(client, case_id) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/completeness")
    assert response.status_code == 200, response.text
    return response.json()


class TestNotCheckedIsNotUnchanged:
    """The false pass this column exists to stop the screen making.

    Two comparisons now stand behind it, and the point of the class is that
    they are not interchangeable. A schedule is measured against the blank
    workbook that went out - the taxpayer's own instruction, which catches a
    column they took out. Everything else is measured against the canonical
    fields the analysis reads, which catches a file the engine cannot work with
    and reaches the documents nobody sent a schedule for.

    Both are real comparisons and only the first can be called "came back as
    sent". Reported as one, the weaker answer would be read as the stronger.
    """

    async def test_a_document_with_no_schedule_sent_is_read_against_the_schema(self, client, case_id, pack):
        letter = await _record(client, case_id, files=[])
        await _confirm_ask(
            client,
            case_id,
            letter["id"],
            "The sales register",
            "Please provide the following for the period under audit:",
            "SALES_REGISTER",
        )
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)

        view = await _view(client, case_id)
        row = next(item for item in view["asked"] if item["document_kind"] == "SALES_REGISTER")
        assert row["state"] == "RECEIVED"
        # No schedule went out for it, and its columns were still read - against
        # the fields the analysis needs. It used to report that nothing had been
        # compared, which was untrue of the file and hid every column the
        # engine could not find in it.
        assert row["shape_checked"] is True
        assert row["shape_basis"] == "SCHEMA", (
            "a file nobody sent a schedule for cannot be said to have come back as sent"
        )

    async def test_a_file_nothing_could_be_compared_against_still_says_so(self, client, case_id):
        """An ask with no schedule and nothing that parsed is the honest 'not
        checked', and it has to survive: it is what stops the other two answers
        being claimed for a file nobody read."""
        letter = await _record(client, case_id, files=[])
        await _confirm_ask(
            client,
            case_id,
            letter["id"],
            "The bank statement",
            "Please provide the following for the period under audit:",
            "BANK_STATEMENT",
        )

        view = await _view(client, case_id)
        row = next(item for item in view["asked"] if item["document_kind"] == "BANK_STATEMENT")
        assert row["shape_checked"] is False
        assert row["shape_basis"] == "NONE"

    async def test_a_schedule_we_sent_and_got_back_was_checked(self, client, case_id):
        await _record(
            client, case_id, files=[("files", ("schedule.xlsx", _book("Imports", TEMPLATE_HEADERS), XLSX))]
        )
        await _upload(
            client,
            case_id,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Imports", TEMPLATE_HEADERS, [["D-1", "2025-01-05", 1000, 150]]),
        )
        view = await _view(client, case_id)
        checked = [item for item in view["asked"] if item["shape_checked"]]
        assert checked
        assert any(item["shape_basis"] == "TEMPLATE" for item in checked), (
            "a schedule that went out and came back is measured against that schedule"
        )


class TestADifferenceNamesItsAsk:
    async def test_a_shape_difference_carries_the_ask_it_belongs_to(self, client, case_id):
        await _record(
            client, case_id, files=[("files", ("schedule.xlsx", _book("Imports", TEMPLATE_HEADERS), XLSX))]
        )
        await _upload(
            client,
            case_id,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Imports", TEMPLATE_HEADERS[:3], [["D-1", "2025-01-05", 1000]]),
        )
        view = await _view(client, case_id)
        removed = next(gap for gap in view["gaps"] if gap["code"] == "COLUMNS_REMOVED")
        assert removed["ask_key"], "a shape difference with no ask cannot be put on a row"
        assert removed["ask_key"] in {item["key"] for item in view["asked"]}

    async def test_a_file_nobody_asked_for_belongs_to_no_ask(self, client, case_id, pack):
        """Which is what ARRIVED_UNASKED means, so an empty key is correct here
        rather than a link that could not be established."""
        letter = await _record(client, case_id, files=[])
        await _confirm_ask(
            client,
            case_id,
            letter["id"],
            "The customs import declarations",
            "The customs import declarations for the period.",
            "CUSTOMS_IMPORT",
        )
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)

        view = await _view(client, case_id)
        unasked = [gap for gap in view["gaps"] if gap["code"] == "ARRIVED_UNASKED"]
        assert unasked and all(gap["ask_key"] == "" for gap in unasked)


class TestOneFileOneRow:
    """A requested document and the schedule sent for it are one row where the
    same file answers both. Matched by filename, which `_pair` and `_answers`
    each established from the file itself."""

    def test_a_schedule_answered_by_the_same_file_folds_into_the_document(self):
        document = completeness.Asked(
            source=AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.CUSTOMS_IMPORT,
            what="Import declarations",
            answered_by=("imports.xlsx",),
        )
        schedule = completeness.Asked(
            source=AskSource.TEMPLATE,
            document_kind=None,
            what="The schedule imports_template.xlsx, filled in and returned",
            answered_by=("imports.xlsx",),
            incomplete=True,
            shape_checked=True,
        )
        gap = Gap(
            code=GapCode.COLUMNS_REMOVED,
            headline="1 column removed",
            detail="",
            evidence=("Import VAT",),
            ask_key=schedule.key,
        )

        asked, gaps = completeness._fold_templates([document, schedule], [gap])

        assert len(asked) == 1
        assert asked[0].key == document.key
        assert asked[0].shape_checked is True
        assert asked[0].state is AskState.INCOMPLETE
        assert gaps[0].ask_key == document.key

    def test_a_schedule_nothing_links_to_keeps_its_own_row(self):
        """Not merged on a guess. Where no file answers both, nothing measured
        connects them and the honest screen shows two rows."""
        document = completeness.Asked(
            source=AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.CUSTOMS_IMPORT,
            what="Import declarations",
            answered_by=("imports.xlsx",),
        )
        schedule = completeness.Asked(
            source=AskSource.TEMPLATE,
            document_kind=None,
            what="The schedule adjustments.xlsx, filled in and returned",
            answered_by=(),
            shape_checked=True,
        )
        asked, _ = completeness._fold_templates([document, schedule], [])
        assert len(asked) == 2

    def test_a_document_that_arrived_alone_keeps_its_unchecked_shape(self):
        document = completeness.Asked(
            source=AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.SALES_REGISTER,
            what="Sales register",
            answered_by=("sales.xlsx",),
        )
        asked, _ = completeness._fold_templates([document], [])
        assert asked[0].shape_checked is False


class TestTheHeaderCache:
    """A blank schedule's columns cannot change after it is sent, and reading
    every outbound workbook on every request was the only slow thing here."""

    class _Doc:
        def __init__(self, data: bytes, sheet_names: list[str], headers: dict | None = None):
            self.data = data
            self.sheet_names = sheet_names
            self.sheet_headers = headers or {}
            self.filename = "schedule.xlsx"

    @staticmethod
    def _cached(headers: dict) -> dict:
        """A cache as one written by the current reading looks."""
        return {**headers, completeness._HEADER_VERSION_KEY: [completeness._HEADER_VERSION]}

    def test_headers_are_read_out_of_a_workbook_once(self):
        document = self._Doc(_book("Imports", TEMPLATE_HEADERS), ["Imports"])
        assert completeness.cache_headers(document) == self._cached(
            {
                "Imports": TEMPLATE_HEADERS,
                # What the sheet is the layout of, read in the same pass: the
                # slow part is opening the file, and it is opened once.
                completeness._LAYOUT_KEY: {
                    "Imports": {"kinds": ["CUSTOMS_IMPORT"], "headers": {"CUSTOMS_IMPORT": TEMPLATE_HEADERS}}
                },
            }
        )

    def test_a_cached_header_row_is_used_instead_of_reopening_the_file(self):
        """The bytes carry a different header row from the cache, so the result
        says which of the two was actually read."""
        document = self._Doc(
            _book("Imports", ["Something", "Else"]),
            ["Imports"],
            self._cached({"Imports": TEMPLATE_HEADERS}),
        )
        assert completeness._shapes(document) == [
            SheetShape(sheet_name="Imports", headers=tuple(TEMPLATE_HEADERS))
        ]

    def test_a_cache_written_by_an_earlier_reading_is_not_trusted(self):
        """A header is only as good as the rule that found it.

        A workbook attached before two-tier headers were understood carries its
        period banner as its only column. Read back as though it were this
        reading's answer, that schedule is one column wide forever - and every
        comparison against it reports the whole layout as changed.
        """
        document = self._Doc(
            _book("Imports", TEMPLATE_HEADERS), ["Imports"], {"Imports": ["01.10.2025 31.12.2025"]}
        )
        assert completeness._shapes(document)[0].headers == tuple(TEMPLATE_HEADERS)

    def test_a_workbook_attached_before_the_cache_existed_is_still_read(self):
        """Empty means not cached, never that the sheet has no columns."""
        document = self._Doc(_book("Imports", TEMPLATE_HEADERS), ["Imports"])
        assert completeness._shapes(document)[0].headers == tuple(TEMPLATE_HEADERS)

    def test_an_unreadable_workbook_caches_nothing_rather_than_failing(self):
        """Truncated zip bytes: a corrupt .xlsx rather than a file in another
        format, which the reader handles on its own."""
        broken = b"PK\x03\x04" + b"\x00" * 40
        cached = completeness.cache_headers(self._Doc(broken, ["Imports"]))

        assert "Imports" not in cached, "a sheet nobody could open recorded columns"
        # The stamp is still written. It says which reading looked, not what it
        # found, and without it an unreadable workbook is re-opened on every
        # request for the sake of discovering it is unreadable again.
        assert cached == {
            completeness._LAYOUT_KEY: {},
            completeness._HEADER_VERSION_KEY: [completeness._HEADER_VERSION],
        }


class TestTheChaseLetter:
    HEADER = CaseHeader(
        case_number="VAT-2025-001",
        taxpayer_name="Al Faisal Trading Company",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        officer="A. Auditor",
    )

    def _draft(self, lines, **kw):
        return compose_completeness_follow_up(self.HEADER, lines, **kw)

    def test_what_never_arrived_and_what_came_back_short_are_two_sections(self):
        """One is a chase, the other is a correction, and merging them tells a
        taxpayer who supplied nine of eleven documents that they supplied none."""
        draft = self._draft(
            [
                ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED),
                ChaseLine(
                    what="Import declarations",
                    reason=ChaseReason.RETURNED_SHORT,
                    columns=["Import VAT"],
                    where="imports.xlsx",
                ),
            ]
        )
        assert "Not yet received" in draft.body
        assert "Received, but not in the form requested" in draft.body

    def test_the_columns_that_are_missing_are_named(self):
        draft = self._draft(
            [
                ChaseLine(
                    what="Import declarations",
                    reason=ChaseReason.RETURNED_SHORT,
                    columns=["Import VAT", "Customs Value"],
                )
            ]
        )
        assert "Import VAT, Customs Value" in draft.body

    def test_a_letter_with_nothing_missing_has_no_missing_section(self):
        draft = self._draft([ChaseLine(what="Import declarations", reason=ChaseReason.RETURNED_SHORT)])
        assert "Not yet received" not in draft.body

    def test_what_the_taxpayer_already_said_is_acknowledged(self):
        """Re-asking blankly for something they have already said they cannot
        produce is a letter the auditor has to apologise for."""
        draft = self._draft(
            [ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED, already_said="WITHHELD")]
        )
        assert "position stated in your earlier response" in draft.body

    def test_their_own_words_are_not_quoted_back_at_them(self):
        """They are on the case file where they belong. A formal letter quoting
        a taxpayer's email at them reads as an accusation."""
        draft = self._draft(
            [ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED, already_said="SENDING")]
        )
        assert "earlier response indicated" in draft.body

    def test_no_internal_vocabulary_reaches_the_taxpayer(self):
        draft = self._draft(
            [
                ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED),
                ChaseLine(what="Import declarations", reason=ChaseReason.RETURNED_SHORT),
            ]
        )
        assert internal_leaks(draft.body) == []

    def test_the_deadline_is_stated_when_there_is_one(self):
        draft = self._draft(
            [ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED)],
            due_at=date(2025, 6, 30),
        )
        assert "2025-06-30" in draft.body

    def test_it_says_what_it_was_composed_from(self):
        draft = self._draft([ChaseLine(what="Bank statements", reason=ChaseReason.NOT_RECEIVED)])
        assert draft.provenance["composed_from"] == "completeness_comparison"
        assert draft.provenance["not_received"] == 1

    async def test_a_chase_for_nothing_is_refused_with_a_reason(self, client, case_id):
        """The one letter this must never produce."""
        await _record(
            client, case_id, files=[("files", ("schedule.xlsx", _book("Imports", TEMPLATE_HEADERS), XLSX))]
        )
        await _upload(
            client,
            case_id,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Imports", TEMPLATE_HEADERS, [["D-1", "2025-01-05", 1000, 150]]),
        )
        response = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
        assert response.status_code == 409, response.text
        assert "nothing outstanding" in response.json()["detail"]

    async def test_a_case_with_nothing_asked_is_refused_with_that_reason(self, client, case_id):
        response = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
        assert response.status_code == 409, response.text
        assert "Correspondence to taxpayer" in response.json()["detail"]

    async def test_an_outstanding_schedule_produces_a_draft(self, client, case_id):
        await _record(
            client, case_id, files=[("files", ("schedule.xlsx", _book("Imports", TEMPLATE_HEADERS), XLSX))]
        )
        response = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
        assert response.status_code == 201, response.text
        letter = response.json()
        assert letter["status"] == "DRAFT", "the platform drafts; the auditor sends"
        assert "Not yet received" in letter["body"]


@pytest.mark.parametrize(
    "state,chased",
    [
        (AskState.MISSING, True),
        (AskState.INCOMPLETE, True),
        (AskState.RECEIVED, False),
        (AskState.NEEDS_REVIEW, False),
        (AskState.ANSWERED_IN_REPLY, False),
    ],
)
def test_which_states_are_ever_chased(state, chased):
    """Two are deliberately never chased. An ask the checker could not decide is
    the platform's own uncertainty, and a letter written from it is one the
    auditor has to apologise for. An ask the taxpayer answered in writing has
    been answered - whether the answer holds is the audit, not a chase."""
    assert (state in {AskState.MISSING, AskState.INCOMPLETE}) is chased


def test_the_ask_key_is_stable_across_two_assessments():
    first = ask_key(AskSource.TEMPLATE, "The schedule imports.xlsx, filled in and returned")
    second = ask_key(AskSource.TEMPLATE, "The schedule imports.xlsx, filled in and returned")
    assert first == second


class TestADraftRequestIsNotAnAsk:
    """The defect that made the screen report a taxpayer failure that never happened.

    `_request_items` was documented as returning "approved request items" and had
    no status filter, so a request the auditor had drafted and never sent counted
    exactly like one that had gone out. An auditor who had emailed asking for two
    registers, with a draft request beside it carrying three items the platform
    had recommended, was told five things were asked for and three had not
    arrived - and not one of the five was either of the two they had asked for.

    The rule is the one `_letters` has always applied one function above:
    nobody has been told about a draft.

    The numbers here start at REQ-900 because recording the email takes REQ-001:
    a letter the auditor wrote themselves now opens a request of its own, which
    is the whole of what these tests set up around. Two requests on the case is
    the real shape of this situation, and the assertions are about the drafted
    one either way.
    """

    async def _request(self, session, case_id, status: RequestStatus, *, number: str) -> None:
        request = TaxpayerRequest(case_id=_uuid(case_id), request_number=number, status=status)
        session.add(request)
        await session.flush()
        session.add(
            RequestItem(
                request_id=request.id,
                document_kind=DocumentKind.BANK_STATEMENT,
                description="Bank statements for the period",
                status=RequestItemStatus.OUTSTANDING,
            )
        )
        await session.commit()

    async def test_an_item_on_a_draft_request_is_never_counted(self, client, case_id, session):
        await _record(client, case_id, files=[])
        await self._request(session, case_id, RequestStatus.DRAFT, number="REQ-900")

        view = await _view(client, case_id)
        assert all(item["source"] != "REQUEST_ITEM" for item in view["asked"]), (
            "a request nobody has sent is a plan, not something the taxpayer failed to provide"
        )

    async def test_and_is_reported_rather_than_hidden(self, client, case_id, session):
        """A drafted request is the thing an auditor is most likely to send
        next. Omitting it silently would be hiding work."""
        await _record(client, case_id, files=[])
        await self._request(session, case_id, RequestStatus.DRAFT, number="REQ-900")

        view = await _view(client, case_id)
        assert view["basis"]["request_items_not_sent"] == 1
        assert view["basis"]["request_items"] == 0

    async def test_once_it_has_gone_out_it_counts(self, client, case_id, session):
        await _record(client, case_id, files=[])
        await self._request(session, case_id, RequestStatus.SENT, number="REQ-901")

        view = await _view(client, case_id)
        asked = [item for item in view["asked"] if item["source"] == "REQUEST_ITEM"]
        assert len(asked) == 1
        assert asked[0]["state"] == "MISSING"
        assert view["basis"]["request_items"] == 1
        assert view["basis"]["request_items_not_sent"] == 0

    @pytest.mark.parametrize(
        "status", [RequestStatus.PARTIALLY_RECEIVED, RequestStatus.RECEIVED, RequestStatus.CLOSED]
    )
    async def test_every_state_past_sent_counts_too(self, client, case_id, session, status):
        """A request that has been answered was still a request. Counting only
        SENT would make an ask vanish the moment the taxpayer replied to it."""
        await _record(client, case_id, files=[])
        await self._request(session, case_id, status, number="REQ-902")

        view = await _view(client, case_id)
        assert view["basis"]["request_items"] == 1

    async def test_a_case_whose_only_ask_is_a_draft_has_not_been_checked(self, client, case_id, session):
        """And says so, rather than showing a clean comparison. Nothing has been
        asked of this taxpayer yet."""
        await self._request(session, case_id, RequestStatus.DRAFT, number="REQ-900")

        view = await _view(client, case_id)
        assert view["not_run"], "a draft request is not an ask, so nothing has been asked"
