"""The statement says whose account it is, and for a long time nothing read it.

Rule 22 takes inter-account transfers out of the comparison against declared
sales, and :mod:`app.investigation.ownership` has always refused to take the
word for it: "internal" means internal to the *bank*, and a transfer inside one
bank is still internal when it lands in somebody else's account there. So the
word is not the evidence; what the line names is, and what decides is whether
that thing is on a list somebody established.

The lists had a hole in them, and :mod:`app.investigation.taxpayer_names` had
already written down its shape:

    A bank statement's account holder would be the strongest source of all,
    and it is absent: nothing parses one.

It was absent because the parser scored its way to the header row of the table
and started there - the block above it, naming the bank, the account and the
holder, was read past as decoration. So a deposit described as ``تحويل داخلي``
naming a sender ``ABC`` had nothing to be put beside, and sat in the honest
third state: claimed, unestablished, left for an auditor to settle by hand. On a
real quarter that was SAR 368.5m of 389.5m - and the statement it arrived on
names its holder on the third line.

Four things hold now, and this file is them.

**The header is read, and what it is not read is visible.** The labels are a
closed vocabulary and declare themselves one: every labelled pair above the
table that no alias matched comes back as unread, so a statement written in
words nobody listed is a gap somebody can see rather than a header silently
producing the screen a header that was read produces.

**A placeholder is not an answer.** A statement printing a dash where the
account number goes has not given one, and a row on the established list that
matches nothing would be evidence the platform does not have.

**The holder and the account are the taxpayer's, by definition** - it is their
statement, on their case - so they join the established lists under a source
that says the bank's own record is where they came from. Neither write
overwrites an earlier one, so a statement attached after an auditor typed a
trade name does not restate their judgement as a document's.

**And the verdict carries the evidence.** The deposit still stays in the
comparison, which it always did. What changes is that the row can now say why:
not "nothing establishes that ABC is the taxpayer", but "this statement is in
the name of AAAA". A near-match is still nobody's to settle but the auditor's.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime

import pytest
from openpyxl import Workbook

from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.ingest.preamble import Preamble, read
from app.ingest.statements import parse_bank_statement
from app.ingest.tabular import parse_rows
from app.investigation import (
    bank_accounts,
    ingestion,
    ownership,
    receipts,
    receipts_service,
    taxpayer_names,
)
from app.investigation.enums import AliasSource, DatasetKind, OwnershipVerdict, ParseStatus
from app.investigation.models import Dataset, PackSheet, ReceiptReading
from app.investigation.questions import INTERNAL_TRANSFER
from app.investigation.taxpayer_names import Known
from app.models import AuditCase, CaseDocument, Taxpayer

pytestmark = pytest.mark.anyio

#: The header block off the real statement, as the file lays it out: the label
#: in one cell and its value in the next, in Arabic, with the account number
#: given as a dash.
HEADER: list[list[object]] = [
    ["أسم البنك", "BANK YOOY", None, None, None],
    ["رقم الحساب", "-", None, None, None],
    ["الاسم", "AAAA", None, None, None],
    ["فتره الكشف", "من", "2024/01/01", "إلى", "2024/03/31"],
    ["رقم التعميم", None, None, None, None],
]

#: One of the seventy credits. It claims an internal transfer, names the sender
#: ABC and the sending account 800008, and is for settling invoices - which is
#: what makes it worth the argument: the narrative says both things at once.
NARRATIVE = "لغرض سداد فواتير تحويل داخلي من ABC رقم حساب المرسل 800008 لغرض سداد فواتير"

TABLE: list[list[object]] = [
    ["Date", "Description", "Debit", "Credit", "Balance"],
    ["2024-01-01", NARRATIVE, None, "5000000", "5000383.25"],
    ["2024-01-03", NARRATIVE, None, "2949000", "7949383.25"],
]


class _Alias:
    """A stored name, as the ownership check reads one."""

    def __init__(self, name: str, source: AliasSource) -> None:
        self.name = name
        self.source = source


def _known(*rows: tuple[str, AliasSource]) -> Known:
    from app.domain import identity

    return Known({identity.normalise(name): _Alias(name, source) for name, source in rows})


_NEXT = [0]


async def _case(session) -> AuditCase:
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Holder {serial}",
        tin=f"30077{serial:05d}",
        vat_number=f"30077{serial:05d}00003",
        contact_phone="+966500000007",
        contact_address="Riyadh",
        email=f"h{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2031-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Whose account the statement is",
        tax_period_from=date(2024, 1, 1),
        tax_period_to=date(2024, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(
    session,
    case: AuditCase,
    *,
    holder: str = "",
    account: str = "",
    current: bool = True,
) -> Dataset:
    """A statement dataset carrying what a header said, without parsing one."""
    document = await _document(session, case, b"x")
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.BANK_STATEMENT,
        version=1 if current else 0,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=current,
        statement_holder=holder,
        statement_bank="BANK YOOY",
        account_reference=account or None,
    )
    session.add(dataset)
    await session.flush()
    return dataset


async def _document(session, case: AuditCase, data: bytes) -> CaseDocument:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.BANK_STATEMENT,
        filename="statement.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        size_bytes=len(data),
        sha256=uuid.uuid4().hex,
        data=data,
    )
    session.add(document)
    await session.flush()
    return document


def _workbook(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Statement"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# ----------------------------------------------------------- reading the header
class TestWhatTheHeaderSays:
    def test_the_holder_is_read_off_the_block_above_the_table(self):
        got = read(HEADER + TABLE, header_index=len(HEADER))

        assert got.holder == "AAAA"
        assert got.bank == "BANK YOOY"

    def test_a_dash_where_the_account_goes_is_not_an_account(self):
        """A row on the established list that matches nothing would be evidence
        the platform does not have."""
        got = read(HEADER + TABLE, header_index=len(HEADER))

        assert got.account == ""

    def test_an_account_the_statement_does_state_is_read(self):
        rows = [["رقم الحساب", "SA03 8000 0000 6080 1016 7519"]] + TABLE
        got = read(rows, header_index=1)

        assert got.account == "SA03 8000 0000 6080 1016 7519"

    def test_the_english_labels_read_the_same(self):
        """Nothing here is tuned to the file it was found on. A statement in
        English states the same facts under its own words."""
        rows = [["Bank Name", "BANK YOOY"], ["Account Name", "AAAA"]] + TABLE
        got = read(rows, header_index=2)

        assert got.holder == "AAAA"
        assert got.bank == "BANK YOOY"

    def test_a_label_nobody_listed_comes_back_rather_than_vanishing(self):
        """The vocabulary is closed and says so. A header this cannot read has
        to be a visible gap, because the alternative is a statement nobody could
        read producing the screen a statement that was read produces."""
        rows = [["رقم التعميم", "77/2024"]] + TABLE
        got = read(rows, header_index=1)

        assert got.holder == ""
        assert ("رقم التعميم", "77/2024") in got.unread

    def test_a_value_already_read_is_not_then_read_as_a_label(self):
        """A row written "period | from | <date> | to | <date>" holds two
        labelled facts. Without this it arrives as three pairs, two of them not
        pairs at all."""
        got = read(HEADER + TABLE, header_index=len(HEADER))

        labels = [label for label, _ in got.unread]
        assert "من" not in labels

    def test_nothing_above_a_table_nobody_found(self):
        """A sheet the parser could not find a table in is not one whose top
        rows are reliably a preamble."""
        assert read(HEADER + TABLE, header_index=None) == Preamble()
        assert read(TABLE, header_index=0) == Preamble()

    def test_a_label_is_nobody_s_value(self):
        """A row of column titles that survived above the real header is not a
        page of labelled facts. "Account Number | Bank Name" read the second as
        the first's answer, and that string went onto the taxpayer's
        established accounts - a row matching nothing, claiming to be the
        evidence a transfer exclusion rests on."""
        rows = [["Account Number", "Bank Name", "Date", "Description"]] + TABLE
        got = read(rows, header_index=1)

        assert got.account == ""
        assert got.bank == ""

    def test_and_a_pair_it_could_not_read_that_way_is_reported(self):
        """The other half of the same rule. A cell this does not recognise
        beside one it does is a shape the reader does not understand, not a
        title row it is right to pass over - so it comes back rather than
        vanishing."""
        got = read([["AAAA", "الاسم"]] + TABLE, header_index=1)

        assert got.holder == ""
        assert got.unread == (("AAAA", "الاسم"),)

    def test_the_rows_of_the_table_are_not_scanned_as_labels(self):
        """Only what sits above the header. A description column holds sentences
        and a figure column holds figures, and neither is a labelled fact."""
        got = read(HEADER + TABLE, header_index=len(HEADER))

        assert all(NARRATIVE not in value for _, value in got.unread)


class TestItReachesTheParsedStatement:
    def test_the_statement_parse_carries_it(self):
        rows = HEADER + TABLE
        got = parse_rows(rows, DocumentKind.BANK_STATEMENT)

        assert got.error is None
        assert got.preamble.holder == "AAAA"

    def test_a_workbook_read_end_to_end_carries_it(self):
        """Through the statement parser the ingest actually calls, not only the
        table reader underneath it."""
        import io

        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        for row in HEADER + TABLE:
            sheet.append(row)
        buffer = io.BytesIO()
        book.save(buffer)

        got = parse_bank_statement(buffer.getvalue())

        assert got.error is None
        assert got.preamble.holder == "AAAA"
        assert got.preamble.bank == "BANK YOOY"
        assert len(got.lines) == 2


# ------------------------------------------------- what it lets the check decide
class TestWhoseAccountItIs:
    def test_a_sender_who_is_not_the_holder_stays_in_the_comparison(self):
        """The deposit always stayed in; what it could not do was say why."""
        found = ownership.of(
            counterparty_name="ABC",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert not found.supports_exclusion

    def test_and_the_row_now_names_whose_account_it_is(self):
        found = ownership.of(
            counterparty_name="ABC",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert "ABC" in found.basis
        assert "in the name of AAAA" in found.basis

    def test_but_it_claims_no_more_than_the_verdict_supports(self):
        """ "So the money came from somewhere else" is a conclusion this verdict
        does not reach: ABC may be another name the taxpayer trades under that
        nobody has established yet, which is what NOT_ESTABLISHED means. The
        sentence states the holder and then states the condition, which is the
        question the auditor is being asked."""
        found = ownership.of(
            counterparty_name="ABC",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert "came from somewhere else" not in found.basis
        assert "only if" in found.basis

    def test_a_sender_who_is_the_holder_is_established(self):
        """The other half of the same fact. A transfer from the taxpayer's own
        account, on a statement that says the account is theirs, is the case the
        exclusion exists for."""
        found = ownership.of(
            counterparty_name="AAAA",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert found.verdict is OwnershipVerdict.ESTABLISHED
        assert found.supports_exclusion

    def test_a_name_written_differently_is_the_same_name(self):
        """Before the near ones: legal form is not part of who a party is.
        "AAAA Trading Est." against a holder "AAAA Trading Co." folds to one
        string, and two names that fold to one string are a fact and not a
        score - :mod:`app.domain.identity` is where that is argued."""
        found = ownership.of(
            counterparty_name="AAAA Trading Est.",
            names=_known(("AAAA Trading Co.", AliasSource.STATEMENT)),
        )

        assert found.verdict is OwnershipVerdict.ESTABLISHED

    def test_a_close_name_is_still_the_auditor_s_to_settle(self):
        """And a genuinely near one is not. "AAAA Alnoor" shares every
        identifying word a holder "AAAA" has and is still another party until
        somebody says otherwise: accepting it here would take money out of a
        test on a resemblance, which is the keyword defect with an extra
        decimal place."""
        found = ownership.of(
            counterparty_name="AAAA Alnoor",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert not found.supports_exclusion
        assert found.resembles == "AAAA"

    def test_and_it_is_asked_once(self):
        """Both sentences put the same question - is this party the taxpayer? -
        and the resemblance puts it better, because it names the name to
        compare. Appending the holder sentence under it would ask twice and
        read as two findings about one line."""
        found = ownership.of(
            counterparty_name="AAAA Alnoor",
            names=_known(("AAAA", AliasSource.STATEMENT)),
        )

        assert "same entity" in found.basis
        assert "only if" not in found.basis

    def test_a_name_the_auditor_typed_is_not_quoted_as_the_document_s(self):
        """A holder an auditor entered is their judgement. Saying "the statement
        is in the name of" about it would dress a judgement as a fact, and the
        ordinary sentence already covers it."""
        found = ownership.of(
            counterparty_name="ABC",
            names=_known(("AAAA", AliasSource.AUDITOR)),
        )

        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert "in the name of" not in found.basis

    def test_a_line_naming_nobody_is_still_the_third_state(self):
        """Narrowing it must not blunt it. A description saying only that a
        transfer is internal names nothing to check, and knowing whose account
        it is does not change that."""
        found = ownership.of(names=_known(("AAAA", AliasSource.STATEMENT)))

        assert found.verdict is OwnershipVerdict.UNKNOWN
        assert not found.supports_exclusion
        assert "in the name of" not in found.basis


# ------------------------------------------------- what it lets the case decide
class TestItReachesTheTaxpayerSLists:
    """The holder and the account are the taxpayer's own, so they are adopted.

    At round time rather than at ingest, which is how the accounts have always
    done it, and for a reason worth more than the symmetry: it is idempotent, so
    a statement attached before this platform could read a header is adopted the
    next time a round looks at the case. Nothing has to be re-uploaded and
    nothing has to be backfilled.
    """

    async def test_the_holder_joins_the_established_names(self, session):
        case = await _case(session)
        await _dataset(session, case, holder="AAAA")

        added = await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)

        assert added == ("AAAA",)
        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.holds("AAAA")
        assert held.on_a_statement == ("AAAA",)

    async def test_it_is_idempotent(self, session):
        case = await _case(session)
        await _dataset(session, case, holder="AAAA")

        await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)
        again = await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)

        assert again == ()
        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert len(held.names) == 1

    async def test_it_does_not_restate_an_auditor_s_judgement_as_a_document_s(self, session):
        """A trade name an auditor typed stays theirs. A statement arriving
        afterwards must not re-source it, because a reader checking a clean
        result is entitled to know which exclusions rest on a document."""
        case = await _case(session)
        await taxpayer_names.remember(
            session, case.taxpayer_id, "AAAA", source=AliasSource.AUDITOR, by="A. Officer"
        )
        await _dataset(session, case, holder="AAAA")

        await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)

        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.basis("AAAA") is AliasSource.AUDITOR
        assert held.on_a_statement == ()

    async def test_a_statement_naming_no_holder_adopts_nothing(self, session):
        """Absent is reported rather than guessed, here as everywhere else."""
        case = await _case(session)
        await _dataset(session, case, holder="")

        assert await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id) == ()

    async def test_a_superseded_version_is_not_read(self, session):
        """The current dataset is the case's answer. A replaced upload naming a
        different holder is not a second holder."""
        case = await _case(session)
        await _dataset(session, case, holder="Old Name", current=False)
        await _dataset(session, case, holder="AAAA")

        assert await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id) == ("AAAA",)

    async def test_a_holder_reads_as_evidenced_and_not_as_somebody_s_word(self, session):
        """The source is new, and ``evidenced`` is a list of the ones that are a
        document. A member added without being put on that list reads as an
        auditor's judgement - which inverts it, because a statement's own header
        is the strongest of the three."""
        case = await _case(session)
        await _dataset(session, case, holder="AAAA")
        await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)

        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert "AAAA" in held.evidenced

    async def test_the_account_goes_where_the_accounts_path_already_looks(self, session):
        """``account_reference`` already meant "which account this statement is
        for" and had no writer anywhere, so the route from a statement to the
        established accounts - ``declared_by_statements`` then
        ``adopt_from_statements`` - read a field nothing ever filled."""
        case = await _case(session)
        await _dataset(session, case, holder="AAAA", account="SA0380000000608010167519")

        assert await bank_accounts.declared_by_statements(session, case.id) == ("SA0380000000608010167519",)
        added = await bank_accounts.adopt_from_statements(session, case.id, case.taxpayer_id)
        assert added == ("SA0380000000608010167519",)


class TestTheIngestWritesIt:
    """Through :func:`app.investigation.ingestion.rebuild_dataset`, which is the
    function an upload actually calls."""

    async def test_a_parsed_statement_lands_its_header_on_the_dataset(self, session):
        case = await _case(session)
        document = await _document(
            session,
            case,
            _workbook(
                [
                    ["أسم البنك", "BANK YOOY"],
                    ["رقم الحساب", "SA0380000000608010167519"],
                    ["الاسم", "AAAA"],
                    ["رقم التعميم", "77/2024"],
                ]
                + TABLE
            ),
        )
        session.add(
            PackSheet(
                case_id=case.id,
                document_id=document.id,
                sheet_name="Statement",
                position=0,
                document_kind=DocumentKind.BANK_STATEMENT,
                confirmed_at=datetime.now(UTC),
            )
        )
        await session.flush()

        dataset = await ingestion.rebuild_dataset(session, case.id, DocumentKind.BANK_STATEMENT)

        assert dataset is not None
        assert dataset.statement_holder == "AAAA"
        assert dataset.statement_bank == "BANK YOOY"
        assert dataset.account_reference == "SA0380000000608010167519"
        # And the label it could not read, visible rather than dropped.
        assert [pair["label"] for pair in dataset.preamble_unread] == ["رقم التعميم"]

    async def test_and_the_upload_alone_makes_the_comparison_answerable(self, session):
        """The two halves joined up, with no round in between.

        The screens that settle these deposits read the established names
        without writing to them, so a holder adopted only at round time would
        be invisible on a case whose wordings are all read and whose next round
        has not run - which is most cases, most of the time. The deposit that
        claimed an internal transfer from ABC can be put beside the fact that
        the account is AAAA's the moment the statement is attached."""
        case = await _case(session)
        document = await _document(session, case, _workbook([["الاسم", "AAAA"]] + TABLE))
        session.add(
            PackSheet(
                case_id=case.id,
                document_id=document.id,
                sheet_name="Statement",
                position=0,
                document_kind=DocumentKind.BANK_STATEMENT,
                confirmed_at=datetime.now(UTC),
            )
        )
        await session.flush()
        await ingestion.rebuild_dataset(session, case.id, DocumentKind.BANK_STATEMENT)

        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.on_a_statement == ("AAAA",)
        found = ownership.of(counterparty_name="ABC", names=held)

        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert "in the name of AAAA" in found.basis

    async def test_an_auditor_s_account_is_not_overwritten_by_a_parse(self, session):
        """The whole weight of a transfer exclusion rests on that field, so a
        decision somebody made is not revised by a later upload."""
        case = await _case(session)
        document = await _document(
            session, case, _workbook([["رقم الحساب", "SA0380000000608010167519"]] + TABLE)
        )
        existing = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.BANK_STATEMENT,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
            account_reference="Typed by the auditor",
        )
        session.add(existing)
        await session.flush()
        sheet = PackSheet(
            case_id=case.id,
            document_id=document.id,
            sheet_name="Statement",
            position=0,
            document_kind=DocumentKind.BANK_STATEMENT,
            confirmed_at=datetime.now(UTC),
        )
        session.add(sheet)
        await session.flush()

        await ingestion._ingest_bank_statement(session, existing, [(sheet, document)])

        assert existing.account_reference == "Typed by the auditor"


class TestTheScreenSaysIt:
    """What the two screens that settle these deposits now carry.

    The verdict was always computed and the wire always carried it; no screen
    ever drew it. So a card could show a wording reading ``تحويل داخلي`` with
    nothing beside it, and an auditor had no way to see that the line names ABC
    while the statement is in the name of AAAA - which is the one fact that
    decides whether the deposit leaves the comparison.
    """

    async def test_the_view_carries_the_holder_in_its_basis(self, session):
        case, _ = await _statement_read_as_internal(session)

        got = await receipts_service.view(session, case.id)
        row = got["wordings"][0]

        assert row["counterparty_named"] == "ABC"
        assert row["ownership"] == OwnershipVerdict.NOT_ESTABLISHED.value
        assert "in the name of AAAA" in row["ownership_basis"]
        # The gate, unchanged by any of this: the deposit stays in.
        assert row["exclusion_supported"] is False
        assert got["unknown_counterparties"] == ["ABC"]
        assert "AAAA" in got["names_established"]

    async def test_and_the_group_card_files_it_as_not_established(self, session):
        """Rule 22's heading is a fact about the taxpayer's accounts, not about
        the word the narrative used."""
        case, _ = await _statement_read_as_internal(session)

        found = await receipts_service.groups(session, case.id)

        assert [group.key for group in found] == [receipts_service.UNSUPPORTED_TRANSFER]

    async def test_a_sender_who_is_the_holder_is_filed_as_the_exclusion(self, session):
        """The other half. A line naming the holder is what the exclusion is
        for, and it reaches it without anybody typing anything."""
        case, _ = await _statement_read_as_internal(session, sender="AAAA")

        found = await receipts_service.groups(session, case.id)

        assert [group.key for group in found] == [INTERNAL_TRANSFER]


async def _statement_read_as_internal(session, *, sender: str = "ABC"):
    """A statement in AAAA's name, one credit, read as an internal transfer."""
    case = await _case(session)
    narrative = f"تحويل داخلي من {sender}"
    document = await _document(
        session,
        case,
        _workbook(
            [["الاسم", "AAAA"]]
            + [
                ["Date", "Description", "Debit", "Credit", "Balance"],
                ["2024-01-01", narrative, None, "5000000", "5000000.00"],
            ]
        ),
    )
    session.add(
        PackSheet(
            case_id=case.id,
            document_id=document.id,
            sheet_name="Statement",
            position=0,
            document_kind=DocumentKind.BANK_STATEMENT,
            confirmed_at=datetime.now(UTC),
        )
    )
    await session.flush()
    dataset = await ingestion.rebuild_dataset(session, case.id, DocumentKind.BANK_STATEMENT)
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=receipts.RECEIPT_QUESTION_KEY,
            fingerprint=receipts.fingerprint(narrative),
            wording=narrative,
            label=Label.EXCLUDED.value,
            reason="Describes a movement between the taxpayer's own accounts.",
            disqualifier=INTERNAL_TRANSFER,
            counterparty_name=sender,
            confirmed=True,
        )
    )
    await session.flush()
    return case, dataset
