"""Gifts and samples in the books, found by reading the chart of accounts.

The audit rule about gifts and samples is not a reconciliation. It asks whether
the accounts *contain* them, and there is no arithmetic that answers it: a
figure is a figure whether the money bought raw materials or was given away.
The answer, where the books hold one, is in the names. A chart with "gifts to
customers" or "عينات مجانية" in it has said something about the nature of what
is in that account.

What that needed was not a new screen and not a word list. The question - what
was this money for - is the one already put to the purchase register and to the
customs declarations, and the pipeline that asks it takes its rows as a
parameter. So the books become a third population under the same question, on
the same card, and the tests here are about that: the rows arrive, the money
is the books' own, and nothing about the register side moved.

Two things are deliberately *not* here, because the rule does not ask for them.

There is no finding. A trial balance says what an account is called and what it
moved by, and neither settles whether the tax on what is in it was recoverable.
What the books can do is send the auditor to the right account with the right
question, which is what the rule itself says to do.

And there is no filter. Which accounts engage the article is the reading's
answer, not this population's - a filter here would be a keyword list deciding
the question before anybody was asked it, which is the defect the readings
exist to replace.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import populations, readings, receipts
from app.investigation.enums import DatasetKind, ParseStatus, ReadingSource
from app.investigation.models import Dataset, LedgerAccount
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A chart in the language the registers this engine is given are written in,
#: with one account whose name is the whole answer and two whose names are not.
ACCOUNTS: list[tuple[str, str, str, str]] = [
    ("4000", "إيرادات مبيعات داخلية", "0.00", "900000.00"),
    ("5300", "هدايا وعينات مجانية للعملاء", "40000.00", "0.00"),
    ("5100", "مواد خام", "600000.00", "0.00"),
]


async def _case(session, number: str) -> AuditCase:
    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.sa",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Books read for what the accounts say",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _with_books(session, case, accounts=None) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.TRIAL_BALANCE,
        filename="tb.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.TRIAL_BALANCE,
        checksum=document.sha256,
        is_current=True,
        parse_status=ParseStatus.PARSED,
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=index + 1,
                gl_account_code=code,
                account_name=name,
                period_debit=Decimal(debit),
                period_credit=Decimal(credit),
            )
            for index, (code, name, debit, credit) in enumerate(ACCOUNTS if accounts is None else accounts)
        ]
    )
    await session.flush()
    return dataset


def _books_question(view):
    """Rule 15's second question: the same one, put to the books."""
    rule = next(entry for entry in view if entry.number == "15")
    return next(
        question
        for question in rule.questions
        if question.key == DEDUCTIBILITY_QUESTION_KEY
        and question.population == populations.LEDGER_ACCOUNTS.label
    )


@pytest.mark.asyncio
class TestTheAccountsReachTheCard:
    async def test_the_article_50_card_asks_the_books_as_well_as_the_register(self, session):
        case = await _case(session, "VAT-2026-10001")
        await _with_books(session, case)
        question = _books_question(await readings.view(session, case.id))

        assert question.available is True
        assert question.population == "Trial balance account names"

    async def test_every_account_is_offered_and_none_is_filtered_out_first(self, session):
        """A filter here would be a keyword list deciding the question before
        anybody was asked it. Which accounts engage the article is the
        reading's answer, and the raw material account is on the list because
        somebody has to say that it does not."""
        case = await _case(session, "VAT-2026-10002")
        await _with_books(session, case)
        question = _books_question(await readings.view(session, case.id))

        assert question.awaiting == len(ACCOUNTS)

    async def test_it_is_the_same_question_and_not_a_second_one(self, session):
        """One reading store, keyed by wording. An account name that also
        appears on an invoice line is read once and the answer applies to
        both - which is what stops two identical descriptions being answered
        differently on two screens."""
        case = await _case(session, "VAT-2026-10003")
        await _with_books(session, case)
        question = _books_question(await readings.view(session, case.id))

        assert question.key == DEDUCTIBILITY_QUESTION_KEY

    async def test_the_card_is_named_for_what_is_now_on_it(self, session):
        case = await _case(session, "VAT-2026-10004")
        await _with_books(session, case)
        rule = next(entry for entry in await readings.view(session, case.id) if entry.number == "15")
        assert rule.title == "Expenditure whose input tax may be restricted"

    async def test_the_register_question_is_untouched(self, session):
        """The books are a third population, not a replacement. A case with no
        register still says so on the register question."""
        case = await _case(session, "VAT-2026-10005")
        await _with_books(session, case)
        rule = next(entry for entry in await readings.view(session, case.id) if entry.number == "15")
        register = rule.questions[0]

        assert register.population == "Purchase register descriptions"
        assert register.available is False
        assert register.unavailable_reason == "No purchase register is attached to this case."


@pytest.mark.asyncio
class TestWhatABooksRowIsWorth:
    async def test_an_account_is_valued_at_what_it_moved_by(self, session):
        case = await _case(session, "VAT-2026-10006")
        await _with_books(session, case)
        rows = await populations.rows_of(session, case.id, populations.LEDGER_ACCOUNTS)
        gifts = next(row for row in rows if row.gl_account_code == "5300")

        assert populations.LEDGER_ACCOUNTS.money([gifts]).amount == Decimal("40000.00")

    async def test_magnitudes_so_a_debit_and_a_credit_do_not_cancel(self, session):
        """The accounts a question engages need not stand on the same side. A
        revenue credit and an expense debit both hold money, and adding them
        signed would report a population smaller than either."""
        case = await _case(session, "VAT-2026-10007")
        await _with_books(session, case)
        rows = await populations.rows_of(session, case.id, populations.LEDGER_ACCOUNTS)

        assert populations.LEDGER_ACCOUNTS.money(rows).amount == Decimal("1540000.00")

    async def test_it_claims_no_tax_rather_than_reporting_nil(self, session):
        """A trial balance carries no VAT column. The tax on what an account
        holds lives in the control accounts and in the invoices behind it, so a
        figure here would be invented - and a zero on a list ordered by tax at
        stake reads as tax that was looked for and found to be nothing."""
        case = await _case(session, "VAT-2026-10008")
        await _with_books(session, case)
        rows = await populations.rows_of(session, case.id, populations.LEDGER_ACCOUNTS)

        assert populations.LEDGER_ACCOUNTS.money(rows).tax == Decimal("0.00")

    async def test_the_code_and_the_name_together_are_what_gets_read(self, session):
        """The name carries the meaning and the code makes it distinct.

        A reading is stored against a fingerprint of this text and applied back
        to every row carrying it, so two rows reading the same are one question
        with one answer - which is what makes a hundred and nineteen accounts
        cheap to settle and is only honest while the text tells them apart.
        """
        case = await _case(session, "VAT-2026-10009")
        await _with_books(session, case)
        rows = await populations.rows_of(session, case.id, populations.LEDGER_ACCOUNTS)

        assert [row.description for row in rows] == [f"{code} - {name}" for code, name, _, _ in ACCOUNTS]

    async def test_one_name_under_two_codes_is_two_wordings(self, session):
        """The defect the code exists to prevent, on the chart that showed it.

        A live trial balance carried مصاريف اخرى twice: once at 1151010006, a
        landed cost held among the assets, and once at 3211020027, an operating
        expense. Under the name alone those are one wording, read once, and
        whichever answer came back is wrong about one of them - silently, because
        a reading applied to every row carrying a wording does not report that
        the rows disagreed.
        """
        case = await _case(session, "VAT-2026-10010")
        await _with_books(
            session,
            case,
            accounts=[
                ("1151010006", "مصاريف اخرى", "12000.00", "0.00"),
                ("3211020027", "مصاريف اخرى", "34000.00", "0.00"),
            ],
        )
        rows = await populations.rows_of(session, case.id, populations.LEDGER_ACCOUNTS)

        assert len(receipts.distinct(rows)) == 2


class TestARowSaysWhichTableItCameFrom:
    def test_the_books_are_their_own_table(self):
        """A row id alone is ambiguous across tables, and an exclusion recorded
        against the wrong one would silently take somebody else's row out of a
        different question's group."""
        assert populations.LEDGER_ACCOUNTS.source_kind is ReadingSource.LEDGER_ACCOUNT

    def test_and_the_register_populations_still_say_register(self):
        assert populations.PURCHASES.source_kind is ReadingSource.REGISTER_ROW
        assert populations.IMPORTS_VAT_PAID.source_kind is ReadingSource.REGISTER_ROW


@pytest.mark.asyncio
class TestACaseWithNoBooks:
    async def test_says_which_document_would_open_it(self, session):
        """Shown rather than hidden. A question quietly absent is a coverage
        claim nobody can check; "no trial balance is attached" is something an
        auditor can act on."""
        case = await _case(session, "VAT-2026-10010")
        question = _books_question(await readings.view(session, case.id))

        assert question.available is False
        assert question.unavailable_reason == "No trial balance is attached to this case."
        assert question.awaiting == 0
