"""What was asked for, against what came back.

Two records the case file already held and never read against each other: the
email the auditor sent with the blank schedules attached to it, and the pack the
taxpayer returned. The questions under test are the three an auditor asks before
opening a single figure - did all of it arrive, did the schedules come back in
the shape they went out in, and did anything turn up that answers nothing.

What is locked in here is mostly what the check must *not* do. It must not show
a clean screen for a case where nothing was ever asked. It must not report the
VAT return as unsolicited, because the auditor put it there themselves. It must
not let a model's account of an email into the comparison without checking the
quotation against the email. And it must not turn any of it into a finding: a
file that came back short is a fact about the file, and what it means is the
auditor's to decide.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

from app.ai.asked_for import read_asked_for, verify
from app.domain.documents import DocumentKind
from app.investigation import completeness, matching

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

TEMPLATE_HEADERS = ["Declaration No", "Import Date", "Customs Value", "Import VAT"]

EMAIL = """Dear Sir/Madam,

Your VAT returns for the period 1 January 2025 to 31 March 2025 have been
selected for audit. Please provide the following within 20 working days:

  1. The sales register for the period.
  2. The purchase register for the period.
  3. The customs import declarations for the period.

Attached is the schedule to be completed and returned with the above.

Yours faithfully,
The audit team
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


def _template(sheet_name: str = "Imports", headers: list[str] | None = None) -> bytes:
    """A blank schedule of the kind an auditor sends out to be filled in."""
    return _book(sheet_name, headers or TEMPLATE_HEADERS)


async def _record(client, case_id, *, files=None, body: str = EMAIL) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data={
            "subject": "VAT audit - documents required",
            "body": body,
            "recipient": "finance@taxpayer.example",
        },
        files=files if files is not None else [("files", ("schedule.xlsx", _template(), XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _upload(client, case_id, kind, name, data) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _confirm(client, case_id) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={}
    )
    assert response.status_code == 200, response.text


async def _completeness(client, case_id) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/completeness")
    assert response.status_code == 200, response.text
    return response.json()


def _codes(view: dict) -> list[str]:
    return [gap["code"] for gap in view["gaps"]]


class TestNothingAsked:
    """A case nobody has asked anything of has not been checked.

    The whole point of the screen is to say what is missing, and "nothing is
    missing" is exactly what a case with no correspondence would otherwise
    show. It is the same false pass the engine's NOT_RUN rule exists to
    prevent, one layer up.
    """

    async def test_it_declines_rather_than_reporting_a_clean_comparison(self, client, case_id):
        view = await _completeness(client, case_id)
        assert view["not_run"], "a case with nothing asked must say so"
        assert view["gaps"] == []
        assert view["asked"] == []

    async def test_the_reason_says_what_to_do_about_it(self, client, case_id):
        view = await _completeness(client, case_id)
        assert "Correspondence to taxpayer" in view["not_run"]

    async def test_what_is_on_the_case_is_still_counted(self, client, case_id, pack):
        """Declining to compare is not declining to look at the file."""
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        view = await _completeness(client, case_id)
        assert view["not_run"]
        assert view["basis"]["documents_received"] == 1
        assert view["received"] == ["sales.xlsx"]


class TestTheSchedulesWeSent:
    """A blank schedule is an ask with a shape, and both halves are checkable."""

    @pytest.fixture
    async def sent(self, client, case_id):
        await _record(client, case_id)
        return case_id

    async def test_a_schedule_that_never_came_back_is_reported(self, client, sent):
        view = await _completeness(client, sent)
        assert "TEMPLATE_NOT_RETURNED" in _codes(view)
        assert view["basis"]["templates_sent"] == 1
        assert view["basis"]["templates_read"] == 1

    async def test_a_schedule_returned_unchanged_raises_nothing_about_its_shape(self, client, sent):
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Imports", TEMPLATE_HEADERS, [["D-1", "2025-01-05", 1000, 150]]),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        shape_codes = {"COLUMNS_REMOVED", "COLUMNS_ADDED", "COLUMNS_REORDERED", "SHEET_RENAMED"}
        assert not shape_codes & set(_codes(view))
        assert "TEMPLATE_NOT_RETURNED" not in _codes(view)

    async def test_a_dropped_column_is_named(self, client, sent):
        """The auditor should not have to open the file to find out which one."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                ["Declaration No", "Import Date", "Customs Value"],
                [["D-1", "2025-01-05", 1000]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        removed = next(gap for gap in view["gaps"] if gap["code"] == "COLUMNS_REMOVED")
        assert removed["evidence"] == ["Import VAT"]

    async def test_an_added_column_is_reported_separately_from_a_dropped_one(self, client, sent):
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                [*TEMPLATE_HEADERS, "Supplier Notes"],
                [["D-1", "2025-01-05", 1000, 150, "n/a"]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        added = next(gap for gap in view["gaps"] if gap["code"] == "COLUMNS_ADDED")
        assert added["evidence"] == ["Supplier Notes"]
        assert "COLUMNS_REMOVED" not in _codes(view)

    async def test_reordering_is_its_own_finding_not_a_wholesale_change(self, client, sent):
        """Same columns in another order is a real difference and a small one.
        Reporting it as four removals and four additions would bury it."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                ["Import VAT", "Customs Value", "Import Date", "Declaration No"],
                [[150, 1000, "2025-01-05", "D-1"]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        assert "COLUMNS_REORDERED" in _codes(view)
        assert "COLUMNS_REMOVED" not in _codes(view)
        assert "COLUMNS_ADDED" not in _codes(view)

    async def test_a_renamed_sheet_is_still_recognised_as_the_schedule(self, client, sent):
        """Otherwise it reads as a schedule that never came back *and* a file
        nobody asked for, which is two wrong answers instead of one right one."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Bayanat", TEMPLATE_HEADERS, [["D-1", "2025-01-05", 1000, 150]]),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        assert "SHEET_NOT_RETURNED" not in _codes(view)
        assert "TEMPLATE_NOT_RETURNED" not in _codes(view)
        renamed = next(gap for gap in view["gaps"] if gap["code"] == "SHEET_RENAMED")
        assert "Bayanat" in renamed["headline"]

    async def test_decoration_on_a_header_is_not_read_as_a_change(self, client, sent):
        """`Customs Value (SAR)` and `Customs Value` are the same column."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                ["Declaration No.", "Import Date", "Customs Value (SAR)", "Import VAT"],
                [["D-1", "2025-01-05", 1000, 150]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        assert "COLUMNS_REMOVED" not in _codes(view)
        assert "COLUMNS_ADDED" not in _codes(view)


class TestTheVatReturn:
    """The auditor's own document, and not a thing the taxpayer was asked for.

    It comes from the authority's records. Reporting it as something that
    arrived against no request would put a permanent line on the screen of
    every case, which is how a screen stops being read.
    """

    async def test_nothing_on_the_screen_is_about_it(self, client, case_id, pack):
        """End to end. The rule itself is TestWhatArrivedUnasked's."""
        await _record(client, case_id)
        await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await _confirm(client, case_id)
        view = await _completeness(client, case_id)
        assert not any("return.xlsx" in gap["evidence"] for gap in view["gaps"])


class TestWhatArrivedUnasked:
    """A file that answers nothing, and the one thing that claim depends on.

    "Nothing on the record asks for this" is a statement about the record. An
    email nobody could read is a part of the record this has not seen, and
    asserting it there would report every file the taxpayer sent as unasked on
    the strength of not having looked - which is the false pass the engine's
    NOT_RUN rule exists to prevent, wearing the opposite face.
    """

    def test_a_file_matching_no_ask_is_reported_and_never_discarded(self):
        gaps = completeness._unasked(
            [_asked(DocumentKind.SALES_REGISTER)],
            [_arrival("tb.xlsx", DocumentKind.TRIAL_BALANCE)],
        )
        assert [gap.code for gap in gaps] == [completeness.GapCode.ARRIVED_UNASKED]
        assert gaps[0].evidence == ("tb.xlsx",)
        assert "not being set aside" in gaps[0].detail

    def test_a_file_that_answers_an_ask_is_not_in_it(self):
        gaps = completeness._unasked(
            [_asked(DocumentKind.SALES_REGISTER)],
            [_arrival("sales.xlsx", DocumentKind.SALES_REGISTER)],
        )
        assert gaps == []

    def test_the_vat_return_is_never_unasked(self):
        """The auditor put it there themselves, out of the authority's records.
        Reporting it would put a permanent line on every case's screen."""
        gaps = completeness._unasked(
            [_asked(DocumentKind.SALES_REGISTER)],
            [_arrival("return.xlsx", DocumentKind.VAT_RETURN)],
        )
        assert gaps == []

    async def test_it_is_not_claimed_while_an_email_is_unread(self, client, case_id, pack):
        await _record(client, case_id)
        await _upload(client, case_id, "TRIAL_BALANCE", "tb.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        view = await _completeness(client, case_id)
        assert view["basis"]["letters_read"] == 0, "the offline stand-in reads no email"
        assert "ARRIVED_UNASKED" not in _codes(view), (
            "an email nobody read cannot establish that nothing asked for this"
        )
        assert "tb.xlsx" in view["received"], "and the file stays on the case either way"


class TestAnAskNoFileCanSettle:
    """An email asks for an explanation, a meeting, a confirmation.

    No attached file answers those and no absence of one disproves them.
    Reporting them as never received would put a gap on the screen that can
    never be closed and that the auditor cannot act on.
    """

    def test_it_is_listed_as_needing_review_rather_than_as_missing(self):
        unclassified = completeness.Asked(
            source=completeness.AskSource.EMAIL,
            document_kind=None,
            what="An explanation of the variance",
            quote="Please explain the variance.",
        )
        assert not unclassified.checkable
        assert unclassified.state is completeness.AskState.NEEDS_REVIEW
        assert _asked(DocumentKind.SALES_REGISTER).state is completeness.AskState.MISSING


class TestTheFourWords:
    """Received, Missing, Incomplete, Needs auditor review.

    The pair that earns its place is the last two, and the difference is what
    an auditor does next: Incomplete is a defect the taxpayer has to fix, and
    Needs auditor review is the check saying it could not decide. A chase
    written from the second should not have been sent.
    """

    @pytest.fixture
    async def sent(self, client, case_id):
        await _record(client, case_id)
        return case_id

    async def test_a_schedule_that_never_came_back_is_missing(self, client, sent):
        view = await _completeness(client, sent)
        schedule = next(item for item in view["asked"] if item["source"] == "TEMPLATE")
        assert schedule["state"] == "MISSING"
        assert schedule["state_label"] == "Missing"

    async def test_a_schedule_returned_whole_is_received(self, client, sent):
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book("Imports", TEMPLATE_HEADERS, [["D-1", "2025-01-05", 1000, 150]]),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        schedule = next(item for item in view["asked"] if item["source"] == "TEMPLATE")
        assert schedule["state"] == "RECEIVED"

    async def test_a_schedule_returned_short_is_incomplete_not_received(self, client, sent):
        """The file arrived. It is not the file that was asked for, and calling
        it received is how a missing column reaches the analysis unnoticed."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                ["Declaration No", "Import Date", "Customs Value"],
                [["D-1", "2025-01-05", 1000]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        schedule = next(item for item in view["asked"] if item["source"] == "TEMPLATE")
        assert schedule["state"] == "INCOMPLETE"
        assert schedule["state_label"] == "Incomplete"

    async def test_an_extra_column_is_not_a_shortfall(self, client, sent):
        """The taxpayer supplied more than was asked for. Chasing them for that
        is how a screen teaches an auditor to stop reading it."""
        await _upload(
            client,
            sent,
            "CUSTOMS_IMPORT",
            "imports.xlsx",
            _book(
                "Imports",
                [*TEMPLATE_HEADERS, "Supplier Notes"],
                [["D-1", "2025-01-05", 1000, 150, "n/a"]],
            ),
        )
        await _confirm(client, sent)
        view = await _completeness(client, sent)
        schedule = next(item for item in view["asked"] if item["source"] == "TEMPLATE")
        assert schedule["state"] == "RECEIVED"


def _asked(kind: DocumentKind) -> "completeness.Asked":
    return completeness.Asked(
        source=completeness.AskSource.REQUEST_ITEM,
        document_kind=kind,
        what=f"The {kind.value.lower()}",
    )


def _arrival(filename: str, kind: DocumentKind) -> "matching.Arrival":
    import uuid

    return matching.Arrival(
        document_id=uuid.uuid4(),
        filename=filename,
        stated_kind=kind,
        read_kinds=frozenset({kind}),
        parsed=True,
    )


class TestWithoutAModel:
    """The email half needs one; the rest does not, and says which is missing.

    The suite runs against the offline stand-in, so this is the configuration
    every one of these tests is in - which makes it the right place to fix the
    behaviour rather than an edge case to note.
    """

    async def test_the_emails_are_not_read_and_the_screen_says_so(self, client, case_id):
        await _record(client, case_id)
        view = await _completeness(client, case_id)
        assert view["basis"]["letters_recorded"] == 1
        assert view["basis"]["letters_read"] == 0
        assert "No model is configured" in view["basis"]["letters_reason"]

    async def test_the_schedules_are_still_compared(self, client, case_id):
        await _record(client, case_id)
        view = await _completeness(client, case_id)
        assert not view["not_run"], "half a comparison is still a comparison"
        assert "TEMPLATE_NOT_RETURNED" in _codes(view)


class TestReadingTheEmail:
    """What a model says the email asked for, checked against the email.

    A model that lists an item the auditor never asked for produces a gap
    nobody can trace to anything, and an auditor chasing a taxpayer for a
    document that was never requested is worse than no screen at all. So every
    item carries the words it was read from, and an item whose words are not in
    the email is discarded before it is counted.
    """

    class _Agent:
        """Stands in for the model. The guard under test is what follows it."""

        def __init__(self, payload: str) -> None:
            self._payload = payload

        async def run(self, **_fields) -> str:
            return self._payload

    async def test_an_item_quoted_from_the_email_is_kept(self):
        payload = (
            '{"items": [{"what": "Sales register", '
            '"quote": "The sales register for the period.", '
            '"document_kind": "SALES_REGISTER"}]}'
        )
        reading = await read_asked_for(
            self._Agent(payload), case_number="C-1", subject="Documents required", body=EMAIL
        )
        assert reading.read
        assert len(reading.items) == 1
        assert reading.items[0].document_kind is DocumentKind.SALES_REGISTER
        assert reading.discarded == 0

    async def test_an_item_quoting_words_that_are_not_there_is_discarded(self):
        payload = (
            '{"items": [{"what": "Bank statements", '
            '"quote": "Please also provide the bank statements for the period.", '
            '"document_kind": "BANK_STATEMENT"}]}'
        )
        reading = await read_asked_for(
            self._Agent(payload), case_number="C-1", subject="Documents required", body=EMAIL
        )
        assert reading.read
        assert reading.items == ()
        assert reading.discarded == 1

    async def test_a_kind_outside_the_catalogue_leaves_the_item_unclassified(self):
        """Rather than inventing a category, or dropping a real ask on a bad label."""
        payload = (
            '{"items": [{"what": "The customs declarations", '
            '"quote": "The customs import declarations for the period.", '
            '"document_kind": "CUSTOMS_DECLARATIONS_XYZ"}]}'
        )
        reading = await read_asked_for(
            self._Agent(payload), case_number="C-1", subject="Documents required", body=EMAIL
        )
        assert len(reading.items) == 1
        assert reading.items[0].document_kind is None
        assert reading.unclassified == 1

    async def test_a_model_that_answers_in_the_wrong_shape_is_not_read(self):
        reading = await read_asked_for(
            self._Agent('{"asked": "everything"}'),
            case_number="C-1",
            subject="Documents required",
            body=EMAIL,
        )
        assert not reading.read
        assert reading.reason

    def test_a_quote_survives_the_spacing_and_punctuation_moving(self):
        """A quotation travels through a model; the words are what must match."""
        assert verify("The sales register for the period", EMAIL)
        assert verify("The  sales register  for the period.", EMAIL)
        assert not verify("The stock register for the period", EMAIL)

    def test_an_empty_or_whole_email_quote_verifies_nothing(self):
        assert not verify("", EMAIL)
        assert not verify(EMAIL * 3, EMAIL)


class TestItIsNotAFinding:
    """A limitation of what we were sent is not non-compliance by the taxpayer.

    The distinction the working rules draw about the file's own limitations
    applies here at full strength: a register that came back two columns short
    might be an export limitation, a different accounting system, or evasion,
    and deciding between those is the audit. So this screen reports and stops.
    """

    async def test_a_gap_carries_no_severity_or_score(self, client, case_id):
        await _record(client, case_id)
        view = await _completeness(client, case_id)
        assert view["gaps"]
        for gap in view["gaps"]:
            assert "severity" not in gap
            assert "confidence" not in gap

    async def test_nothing_reaches_the_exception_log(self, client, case_id, pack):
        await _record(client, case_id)
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        before = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()

        view = await _completeness(client, case_id)
        assert view["gaps"], "the comparison must have found something to make this meaningful"

        after = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
        assert after["counts"] == before["counts"]
        assert {e["rule_id"] for e in after["exceptions"]} == {
            e["rule_id"] for e in before["exceptions"]
        }

    async def test_it_does_not_move_the_sign_off_gate(self, client, case_id, pack):
        await _record(client, case_id)
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await _confirm(client, case_id)
        before = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()

        await _completeness(client, case_id)

        after = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert [b["code"] for b in after["blockers"]] == [b["code"] for b in before["blockers"]]
        assert [w["code"] for w in after["warnings"]] == [w["code"] for w in before["warnings"]]


class TestTheOutboundFileStaysOutbound:
    """Reading a template's header row must not make it evidence.

    The storage rule for outbound files exists because an empty schedule read
    as a register classifies as one, contributes no rows, and puts a population
    of zero behind checks that then report a clean file. Opening it to see what
    shape we sent is a different act, and this is what keeps them different.
    """

    async def test_the_template_produces_no_sheets_and_no_dataset(self, client, session, case_id):
        import uuid as _uuid

        from sqlalchemy import select

        from app.domain.documents import DocumentPack
        from app.investigation.models import Dataset, PackSheet
        from app.models import CaseDocument

        await _record(client, case_id)
        view = await _completeness(client, case_id)
        assert view["basis"]["templates_read"] == 1, "the header row must actually have been read"

        wanted = _uuid.UUID(case_id)
        outbound = (
            await session.scalars(
                select(CaseDocument).where(
                    CaseDocument.case_id == wanted, CaseDocument.pack == DocumentPack.OUTBOUND
                )
            )
        ).all()
        assert len(outbound) == 1, "the schedule should be on the case as an outbound file"

        ids = [document.id for document in outbound]
        sheets = (
            await session.scalars(select(PackSheet).where(PackSheet.document_id.in_(ids)))
        ).all()
        datasets = (
            await session.scalars(select(Dataset).where(Dataset.document_id.in_(ids)))
        ).all()
        assert sheets == [], "reading a header row must not classify the template"
        assert datasets == [], "and must not put a population behind it"

    async def test_it_is_not_counted_as_something_the_taxpayer_sent(self, client, case_id):
        await _record(client, case_id)
        view = await _completeness(client, case_id)
        assert "schedule.xlsx" not in view["received"]
        assert view["basis"]["documents_received"] == 0
