"""A card that states a question and then says the rule asks none.

Case 5 carried a VAT return and a bank statement, and rule 22's card drew its
question, its three answers and the article behind it - then put an amber note
under all of it reading "Rule 22 asks no question under 'RULE-22' that this
screen settles." Below that it offered one population, "Not yet read", 78
transactions. Below *that*, folded away, the panel that reads rule 22's deposits
had read all five distinct wordings, labelled four of them as payment for a
supply and one as an internal transfer naming an account nobody has established.

Three things on one screen and two of them false.

**The refusal was structural and the caller could not have known.** Rule 22's
two questions carry no population: their rows are bank credits with accounts and
a regime the generic reading service knows nothing about, so they have a service
of their own and the generic route refuses them deliberately. The populations
block asks for every question's rows to be read without knowing which, and the
refusal came back as an error.

**And the error froze the screen.** The caller stopped on it and never reloaded,
so the populations stayed at the snapshot taken before any reading existed - for
the rest of the session, while the panel below went on reading, labelling and
agreeing. The grouping itself was never wrong: an unconfirmed reading is placed
by what it says, not held back for want of an auditor's agreement, and the test
below pins that so a future change to the confirm gate cannot quietly make "Not
yet read" true.

So the route answers instead of refusing - the same shape ``kinds`` already
uses for a rule with no limb that collects - and the question says on the wire
that its reading happens elsewhere, so the screen stops asking.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.investigation import readings as readings_service
from app.investigation import receipts, receipts_service
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading
from app.investigation.reading_groups import UNDESCRIBED, UNREAD
from app.models import AuditCase, CaseDocument, Taxpayer

pytestmark = pytest.mark.anyio

_NEXT = [0]

#: The wording off the real statement, and the one that matters: it claims an
#: internal transfer and names the account it came from, which nobody has
#: established as the taxpayer's. 94% of the period's deposits carried it.
TRANSFER = "لغرض سداد فواتير تحويل داخلي من ABC رقم حساب المرسل 800008 لغرض سداد فواتير"

#: One that reads as what it says it is, so the two do not land in one group.
INVOICES = "لغرض سداد فواتير هوية المحول 222222 المودع EFG"


async def _case(session) -> AuditCase:
    _NEXT[0] += 1
    serial = _NEXT[0]
    taxpayer = Taxpayer(
        name=f"Deposits {serial}",
        tin=f"30055{serial:05d}",
        vat_number=f"30055{serial:05d}00003",
        contact_phone="+966500000005",
        contact_address="Riyadh",
        email=f"d{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2029-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Deposits read by their own service",
        tax_period_from=date(2024, 1, 1),
        tax_period_to=date(2024, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _statement(session, case: AuditCase, *, confirmed: bool) -> None:
    """Two wordings over three credits, read by a model and agreed or not."""
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.BANK_STATEMENT,
        filename="statement.xlsx",
        content_type="application/vnd.ms-excel",
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"x",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.BANK_STATEMENT,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=3,
    )
    session.add(dataset)
    await session.flush()

    rows = ((1, TRANSFER, "5000000.00"), (2, TRANSFER, "2949000.00"), (3, INVOICES, "99000.00"))
    for number, wording, amount in rows:
        session.add(
            BankLine(
                dataset_id=dataset.id,
                row_number=number,
                transaction_date=date(2024, 1, number),
                description=wording,
                deposit_amount=Decimal(amount),
            )
        )
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=receipts.RECEIPT_QUESTION_KEY,
            fingerprint=receipts.fingerprint(TRANSFER),
            wording=TRANSFER,
            label=Label.EXCLUDED.value,
            reason="Describes a movement between the taxpayer's own accounts.",
            account_reference="800008",
            disqualifier="INTERNAL_TRANSFER",
            confirmed=confirmed,
        )
    )
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=receipts.RECEIPT_QUESTION_KEY,
            fingerprint=receipts.fingerprint(INVOICES),
            wording=INVOICES,
            label=Label.ENGAGES.value,
            reason="A third party settling a balance against sales invoices.",
            confirmed=confirmed,
        )
    )
    await session.flush()


# --------------------------------------------- the grouping was never the fault
class TestAReadingThatHasHappenedIsNotUnread:
    """``UNREAD`` means nothing read it, and must go on meaning only that.

    The confirm gate decides what a *check* may rest on. It does not decide
    whether a description was read, and a screen that conflated the two reported
    a register somebody had worked through as one nobody had touched.
    """

    async def test_an_unconfirmed_reading_is_placed_by_what_it_says(self, session):
        case = await _case(session)
        await _statement(session, case, confirmed=False)

        groups = await receipts_service.groups(session, case.id)

        assert groups
        assert UNREAD not in {group.key for group in groups}

    async def test_agreeing_it_does_not_move_it(self, session):
        """The same populations either way. What agreement changes is whether a
        check may rest on them, which is a different question and a different
        screen."""
        unsettled = await _case(session)
        await _statement(session, unsettled, confirmed=False)
        settled = await _case(session)
        await _statement(session, settled, confirmed=True)

        before = await receipts_service.groups(session, unsettled.id)
        after = await receipts_service.groups(session, settled.id)

        assert [(g.key, len(g.members)) for g in before] == [(g.key, len(g.members)) for g in after]

    async def test_a_credit_with_no_narrative_is_the_one_thing_left_to_place(self, session):
        """Narrowing it must not blunt it. A line carrying no description has
        not been read and nothing could read it, so it keeps a pile of its own.

        That pile is not "Not yet read": case 8's undescribed lines sat under
        that heading marked as waiting for the reader, and no reader would ever
        reach them. They are their own heading, and nothing is left unread."""
        case = await _case(session)
        await _statement(session, case, confirmed=False)
        dataset = await _current_statement(session, case.id)
        session.add(
            BankLine(
                dataset_id=dataset.id,
                row_number=4,
                transaction_date=date(2024, 1, 4),
                description="",
                deposit_amount=Decimal("1000.00"),
            )
        )
        await session.flush()

        groups = {group.key: group for group in await receipts_service.groups(session, case.id)}

        assert UNDESCRIBED in groups
        assert len(groups[UNDESCRIBED].members) == 1
        assert UNREAD not in groups


async def _current_statement(session, case_id) -> Dataset:
    from sqlalchemy import select

    return await session.scalar(
        select(Dataset).where(
            Dataset.case_id == case_id,
            Dataset.kind == DatasetKind.BANK_STATEMENT,
            Dataset.is_current.is_(True),
        )
    )


# ------------------------------------------- the question says where it is read
class TestTheQuestionSaysWhereItIsRead:
    """One fact, stated by the server, rather than two copies that drifted."""

    def test_rule_22_s_questions_are_read_by_a_service_of_their_own(self):
        rule = next(r for r in readings_service.rules() if r.number == "22")

        assert rule.questions
        assert all(question.population is None for question in rule.questions)

    async def test_the_view_carries_it_so_the_screen_need_not_guess(self, session):
        case = await _case(session)
        await _statement(session, case, confirmed=False)

        cards = await readings_service.view(session, case.id)
        rule = next(card for card in cards if card.number == "22")

        assert rule.questions
        assert all(question.read_elsewhere for question in rule.questions)

    async def test_a_question_the_generic_reader_serves_says_so(self, session):
        """The other side of the same claim. Rule 15's purchases are read by the
        generic service, and a flag true everywhere would tell a screen nothing."""
        case = await _case(session)
        await _statement(session, case, confirmed=False)

        cards = await readings_service.view(session, case.id)
        rule = next(card for card in cards if card.number == "15")

        assert rule.questions
        assert not any(question.read_elsewhere for question in rule.questions)


# ------------------------------------------------- the route answers, not refuses
class TestTheRouteAnswersInsteadOfRefusing:
    async def test_asking_the_generic_route_to_read_rule_22_is_not_an_error(self, client, case_id):
        """It used to be a 404, and the caller painted the refusal on the card.
        The same shape ``kinds`` already uses: a caller that asks anyway gets
        "nothing here to do" rather than an error it has to special-case."""
        response = await client.post(f"/api/cases/{case_id}/investigation/readings/22/RULE-22/read")

        assert response.status_code == 200
        reading = response.json()["reading"]
        assert reading["read"] == 0
        assert reading["outcome"] == "NOTHING_TO_READ"

    async def test_it_says_where_the_reading_does_happen(self, client, case_id):
        """A caller told only "nothing to do" learns nothing. An auditor reading
        it on the card has to be able to tell this from a check that failed."""
        response = await client.post(f"/api/cases/{case_id}/investigation/readings/22/RULE-22/read")

        said = response.json()["reading"]["reason"]
        assert "service of its own" in said
        assert "panel below" in said

    async def test_the_old_refusal_is_gone_from_it(self, client, case_id):
        """The sentence that was on screen, named so this cannot come back
        quietly."""
        response = await client.post(f"/api/cases/{case_id}/investigation/readings/22/RULE-22/read")

        assert "asks no question" not in response.text

    async def test_a_rule_that_asks_nothing_under_that_key_is_still_refused(self, client, case_id):
        """Narrowing it must not blunt it either. A key no rule asks is a caller
        bug and still a 404; what changed is a key a rule does ask, through a
        service this route does not own."""
        response = await client.post(f"/api/cases/{case_id}/investigation/readings/22/NOT-A-QUESTION/read")

        assert response.status_code == 404

    async def test_the_generic_route_still_reads_the_questions_it_owns(self, client, case_id):
        """Rule 15's purchases go through it, and must go on doing so. A guard
        that caught every question would have turned the whole reader off."""
        response = await client.post(f"/api/cases/{case_id}/investigation/readings/15/PR-BLK/read")

        assert response.status_code == 200
        assert "service of its own" not in response.text


# ------------------------------------- a group somebody settled says it is settled
class TestAConfirmedGroupSaysSo:
    """The chip used to be the group's *kind*, which confirming does not change.

    So an auditor who pressed "Confirm these 6 account(s)", watched the card
    reload and found it reading "Ready to confirm" over the same six accounts
    concluded the button had not worked - and pressing it again reported "6
    account(s) confirmed from 0 distinct naming(s)", which is what re-doing
    settled work looks like from the inside and reads as a failure.

    The count is the group's own, taken from the reading that placed each row.
    """

    async def test_a_group_of_agreed_readings_counts_them(self, session):
        case = await _case(session)
        await _statement(session, case, confirmed=True)

        groups = await receipts_service.groups(session, case.id)

        assert groups
        assert all(group.settled == group.total for group in groups)

    async def test_a_group_nobody_has_agreed_counts_none(self, session):
        case = await _case(session)
        await _statement(session, case, confirmed=False)

        groups = await receipts_service.groups(session, case.id)

        assert groups
        assert all(group.settled == 0 for group in groups)

    async def test_it_is_not_the_same_thing_as_a_row_the_auditor_answered(self, session):
        """``answered`` counts the rows they worked one at a time. A group can be
        wholly settled with nobody having touched a single row, which is the
        ordinary case and the one the chip is about."""
        case = await _case(session)
        await _statement(session, case, confirmed=True)

        groups = await receipts_service.groups(session, case.id)

        assert all(group.settled == group.total for group in groups)
        assert all(group.answered == 0 for group in groups)

    async def test_the_count_reaches_the_api(self, session):
        """Where the screen reads it. A count the server derives and the client
        cannot see is a count the client derives differently."""
        from app.routers.investigation import _group_out

        case = await _case(session)
        await _statement(session, case, confirmed=True)

        groups = await receipts_service.groups(session, case.id)
        out = [_group_out(group, {}) for group in groups]

        assert out
        assert all(row.settled == row.total for row in out)
