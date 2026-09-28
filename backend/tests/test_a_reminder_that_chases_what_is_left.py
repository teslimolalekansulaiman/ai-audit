"""The two reminders, and the three ways an auditor stops the clock.

The reminder is the letter with the most to get wrong. It goes out to a
taxpayer who has already been written to once, it carries a legal obligation
from the second rung onwards, and the thing it asks for is the thing the
auditor is least likely to have re-checked. So the tests here are mostly about
what it must *not* say: an item that already arrived, a citation nobody
retrieved, a second reminder before a first, an interval that reads as a
statutory deadline.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.domain.documents import DocumentKind
from app.investigation import completeness, service
from app.investigation.correspondence import CaseHeader, ChaseLine, ChaseReason, compose_reminder
from app.investigation.enums import (
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    RequestItemStatus,
    RequestStatus,
)
from app.investigation.models import Correspondence, RequestItem, TaxpayerRequest
from app.investigation.schemas import DeferFlagBody, GrantExtensionBody, RecordContactBody
from app.investigation.sla import Audience, ResponseState, Tone

pytestmark = pytest.mark.anyio

HEADER = CaseHeader(
    case_number="VAT-2026-0041",
    taxpayer_name="Tabuk Cement Co.",
    tax_period_from=date(2025, 1, 1),
    tax_period_to=date(2025, 12, 31),
    officer="Mohammed Al-Balawi",
)
OUTSTANDING = [ChaseLine(what="Purchase register, full period", reason=ChaseReason.NOT_RECEIVED)]


@dataclass
class _Hit:
    reference: str
    title: str
    excerpt: str
    source: str = "corpus"
    score: float = 0.9
    citation_id: str = ""


class _Corpus:
    """A corpus that answers. The suite runs without one, and the letter that
    quotes nothing has to be tested against the letter that quotes something."""

    configured = True

    def __init__(self, hits: list[_Hit]) -> None:
        self.hits = hits
        self.asked: list[str] = []

    async def search(self, query: str, *, top_k: int = 3) -> list[_Hit]:
        self.asked.append(query)
        return self.hits[:top_k]

    def describe(self) -> str:
        return "a corpus, for this test"


COOPERATION = _Hit(
    reference="VAT Implementing Regulations, Article 64(6)",
    title="Examination and assessment procedures",
    excerpt="taxable persons shall cooperate in respect of the examination conducted by the Authority.",
    citation_id="7f3ac21",
)


# ------------------------------------------------------------ the composer
class TestWhatTheLetterSays:
    def test_the_first_reminder_carries_no_regulatory_reference(self):
        # Deliberate. At the first rung the likeliest cause is a letter that
        # reached the wrong mailbox; opening with a legal provision reads as a
        # threat over an administrative slip.
        draft = compose_reminder(HEADER, OUTSTANDING, number=1)
        assert "Obligation to cooperate" not in draft.body
        assert draft.provenance["citations"] == []

    def test_the_first_reminder_offers_to_trace_what_they_may_have_sent(self):
        draft = compose_reminder(HEADER, OUTSTANDING, number=1)
        assert "already been sent" in draft.body

    def test_the_second_quotes_only_what_was_retrieved(self):
        from app.investigation.correspondence import RetrievedProvision

        provision = RetrievedProvision(
            reference="VAT Implementing Regulations, Article 64(6)",
            text="taxable persons shall cooperate in respect of the examination.",
            citation_id="7f3ac21",
        )
        draft = compose_reminder(HEADER, OUTSTANDING, number=2, provisions=[provision])
        assert "Article 64(6)" in draft.body
        assert draft.provenance["citations"] == ["7f3ac21"]

    def test_and_has_no_such_paragraph_when_nothing_was_retrieved(self):
        # Not a heading over an apology. The letter simply does not have the
        # section: an issue is allowed to have no regulatory basis.
        draft = compose_reminder(HEADER, OUTSTANDING, number=2, provisions=[])
        assert "Obligation to cooperate" not in draft.body
        assert "Article" not in draft.body

    def test_an_escalation_says_what_happens_next_without_threatening_a_penalty(self):
        draft = compose_reminder(HEADER, OUTSTANDING, number=3, tone=Tone.ESCALATION)
        assert "concluded on the information available" in draft.body
        assert "penalty" not in draft.body.lower()
        assert "fine" not in draft.body.lower()

    def test_a_gentle_reminder_does_not_say_it_at_all(self):
        """At the first rungs the likeliest cause is a letter that reached the
        wrong mailbox. Answering an administrative slip with a consequence
        spends the escalation the later rungs need."""
        draft = compose_reminder(HEADER, OUTSTANDING, number=1, tone=Tone.GENTLE)
        assert "concluded on the information available" not in draft.body

    def test_no_rung_mentions_a_penalty(self):
        """Not even the letter to the chief executive, where the temptation is
        greatest. Whether a penalty arises is not settled by silence and is not
        this letter's to assert."""
        for number, tone, audience in (
            (1, Tone.GENTLE, Audience.TAXPAYER),
            (2, Tone.GENTLE, Audience.TAXPAYER),
            (3, Tone.ESCALATION, Audience.TAXPAYER),
            (4, Tone.EXECUTIVE, Audience.CFO),
            (5, Tone.EXECUTIVE, Audience.CEO),
        ):
            body = compose_reminder(
                HEADER, OUTSTANDING, number=number, tone=tone, audience=audience
            ).body.lower()
            assert "penalty" not in body and "seiz" not in body, f"rung {number}"

    def test_the_letter_names_dates_and_never_intervals(self):
        # "You have had twenty days" beside a quoted provision reads as a
        # statutory deadline, and there is not one. The standard is ours.
        draft = compose_reminder(
            HEADER,
            OUTSTANDING,
            number=2,
            request_sent_on=date(2026, 8, 9),
            previous_reminders=[(1, date(2026, 8, 29))],
            due_at=date(2026, 10, 8),
        )
        for phrase in ("20 days", "40 days", "60 days", "twenty days", "within 20"):
            assert phrase not in draft.body
        assert "2026-08-29" in draft.body

    def test_it_quotes_the_earlier_reminder_back_so_it_can_be_checked(self):
        draft = compose_reminder(HEADER, OUTSTANDING, number=2, previous_reminders=[(1, date(2026, 8, 29))])
        assert "our reminder of 2026-08-29" in draft.body

    def test_the_dates_it_states_may_not_be_reworded_by_a_generator(self):
        draft = compose_reminder(HEADER, OUTSTANDING, number=2, previous_reminders=[(1, date(2026, 8, 29))])
        opening = next(block for block in draft.blocks if block.key == "opening")
        assert opening.frozen, "the taxpayer checks these dates against their own record"

    def test_a_rung_is_numbered_from_one(self):
        with pytest.raises(ValueError, match="numbered from one"):
            compose_reminder(HEADER, OUTSTANDING, number=0)

    def test_an_executive_letter_says_what_it_is_about_before_it_says_it_is_late(self):
        """Its reader has not seen the request, the reminders or the items.
        Escalating at somebody who does not know what the letter concerns is how
        a department ends up explaining itself afterwards."""
        draft = compose_reminder(
            HEADER,
            OUTSTANDING,
            number=4,
            name="Escalation to the CFO",
            tone=Tone.EXECUTIVE,
            audience=Audience.CFO,
        )
        assert "This letter concerns a VAT audit" in draft.body
        assert "not because of anything you are personally said to have done" in draft.body

    def test_and_addresses_the_office_rather_than_inventing_a_name(self):
        """The platform holds a company and an audit, not a finance officer's
        name. The auditor puts theirs in when they send it."""
        draft = compose_reminder(HEADER, OUTSTANDING, number=4, tone=Tone.EXECUTIVE, audience=Audience.CFO)
        assert draft.body.startswith("To the CFO,")


# -------------------------------------------------------------- the service
def _ago(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def _sent_request(
    session,
    case_id,
    *,
    days_ago: int = 25,
    number: str = "REQ-001",
    items: tuple[str, ...] = ("Purchase register for the period",),
):
    request = TaxpayerRequest(
        case_id=uuid.UUID(str(case_id)),
        request_number=number,
        status=RequestStatus.SENT,
        sent_at=_ago(days_ago),
    )
    session.add(request)
    await session.flush()
    for description in items:
        session.add(
            RequestItem(
                request_id=request.id,
                document_kind=DocumentKind.PURCHASE_REGISTER,
                description=description,
                status=RequestItemStatus.OUTSTANDING,
            )
        )
    await session.commit()
    return request


async def _mark_sent(session, record, *, days_ago: int = 1):
    record.status = CorrespondenceStatus.SENT
    record.sent_at = _ago(days_ago)
    await session.commit()


class TestWhichReminderGetsDrafted:
    async def test_the_number_is_derived_and_not_asked_for(self, session, case_id):
        request = await _sent_request(session, case_id)
        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record is not None, reason
        assert record.reminder_number == 1

    async def test_a_second_reminder_cannot_precede_a_first(self, session, case_id):
        # Not a validation message: there is no input to get wrong. The next
        # unsent rung is a fact the record holds.
        request = await _sent_request(session, case_id, days_ago=63)
        first, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert first.reminder_number == 1

    async def test_the_second_follows_once_the_first_has_gone(self, session, case_id):
        request = await _sent_request(session, case_id, days_ago=44)
        first, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        await _mark_sent(session, first, days_ago=20)
        second, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert second is not None, reason
        assert second.reminder_number == 2

    async def test_past_the_last_rung_there_is_no_further_letter(self, session, case_id):
        request = await _sent_request(session, case_id, days_ago=70)
        for rung in range(1, 6):
            record, reason = await service.draft_reminder(
                session,
                uuid.UUID(str(case_id)),
                request.id,
                recipient="cfo@example.com",
            )
            assert record is not None, f"rung {rung}: {reason}"
            await _mark_sent(session, record, days_ago=60 - rung * 5)

        past, reason = await service.draft_reminder(
            session, uuid.UUID(str(case_id)), request.id, recipient="cfo@example.com"
        )
        assert past is None
        assert "decision" in reason and "auditor" in reason

    async def test_an_executive_rung_is_refused_without_an_address(self, session, case_id):
        """A finance officer's address is not a fact this platform holds about a
        company, and a letter with nowhere to go is not a draft."""
        request = await _sent_request(session, case_id, days_ago=70)
        for _ in range(3):
            record, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
            await _mark_sent(session, record, days_ago=40)

        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record is None
        assert "the CFO" in reason and "address" in reason

    async def test_and_drafted_once_one_is_supplied(self, session, case_id):
        request = await _sent_request(session, case_id, days_ago=70)
        for _ in range(3):
            record, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
            await _mark_sent(session, record, days_ago=40)

        record, reason = await service.draft_reminder(
            session, uuid.UUID(str(case_id)), request.id, recipient="cfo@taxpayer.example"
        )
        assert record is not None, reason
        assert record.recipient == "cfo@taxpayer.example"
        assert record.reminder_number == 4

    async def test_a_request_with_no_sent_date_is_refused_with_the_reason(self, session, case_id):
        request = await _sent_request(session, case_id)
        request.sent_at = None
        await session.commit()
        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record is None
        assert "no date" in reason

    async def test_a_request_on_another_case_is_refused(self, session, case_id):
        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), uuid.uuid4())
        assert record is None
        assert "not on this case" in reason


class TestWhatItChases:
    def test_an_ask_that_arrived_produces_no_line(self):
        # The most damaging letter in this process, and the reason the list is
        # computed from the comparison at the moment of drafting rather than
        # copied off the request. Tested on the shared builder, which is what
        # every chasing letter goes through.
        arrived = completeness.Asked(
            source=completeness.AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.PURCHASE_REGISTER,
            what="Purchase register for the period",
            origin="REQ-001",
            answered_by=("purchases.xlsx",),
        )
        still_out = completeness.Asked(
            source=completeness.AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.BANK_STATEMENT,
            what="Bank statements for the period",
            origin="REQ-001",
        )
        lines = service._chase_lines(SimpleNamespace(asked=[arrived, still_out], gaps=[]))
        assert [line.what for line in lines] == ["Bank statements for the period"]

    async def test_a_reminder_with_nothing_to_chase_is_refused_with_a_reason(self, session, case_id):
        # An empty letter is the one thing this must never produce. Which
        # refusal comes back depends on why there is nothing: the comparison
        # declining because nothing is on record, or running and finding
        # everything settled. Both are a reason an auditor can act on, and
        # neither is a letter.
        request = await _sent_request(session, case_id, items=())
        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record is None
        assert len(reason) > 30 and reason.endswith(".")

    async def test_it_is_a_draft_and_nothing_is_sent(self, session, case_id):
        request = await _sent_request(session, case_id)
        record, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record.status is CorrespondenceStatus.DRAFT
        assert record.sent_at is None

    async def test_a_drafted_reminder_does_not_satisfy_its_own_rung(self, session, case_id):
        from app.investigation import clocks

        request = await _sent_request(session, case_id)
        await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        await session.commit()
        standing = await clocks.for_case(session, uuid.UUID(str(case_id)))
        assert standing[0].state is ResponseState.RUNG_DUE
        assert standing[0].rung == 1

    async def test_a_draft_for_one_request_does_not_discard_anothers(self, session, case_id):
        # A case runs one clock per request. Superseding by rung alone would
        # quietly throw away the letter still waiting to go on the first ask
        # the moment the second ask reached the same rung.
        first = await _sent_request(session, case_id, number="REQ-001", days_ago=25)
        second = await _sent_request(session, case_id, number="REQ-002", days_ago=22)
        one, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), first.id)
        await session.commit()
        two, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), second.id)
        await session.commit()

        await session.refresh(one)
        assert one.status is CorrespondenceStatus.DRAFT, "the first request's draft still has to go out"
        assert two.status is CorrespondenceStatus.DRAFT

    async def test_redrafting_the_same_rung_replaces_its_own_draft(self, session, case_id):
        request = await _sent_request(session, case_id)
        one, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        await session.commit()
        two, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        await session.commit()

        await session.refresh(one)
        assert one.status is CorrespondenceStatus.SUPERSEDED
        assert two.version == 2

    async def test_it_hangs_off_the_request_it_chases(self, session, case_id):
        request = await _sent_request(session, case_id)
        record, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record.request_id == request.id


async def _climb_to(session, case_id, request, rung: int, *, regulation=None):
    """Sends every rung below ``rung``, then drafts that one.

    The provisions arrive at the escalation rather than at a fixed number,
    because the ladder is configuration. A test that hard-coded "the second"
    would pass on today's ladder and quietly test nothing on tomorrow's.
    """
    for _ in range(rung - 1):
        record, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert record is not None, reason
        await _mark_sent(session, record, days_ago=20)
    return await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id, regulation=regulation)


class TestTheCitationComesFromTheCorpus:
    async def test_the_escalation_asks_about_the_obligation_not_an_article(self, session, case_id):
        corpus = _Corpus([COOPERATION])
        request = await _sent_request(session, case_id, days_ago=44)
        await _climb_to(session, case_id, request, 3, regulation=corpus)
        assert corpus.asked, "the escalation retrieves rather than recites"
        query = corpus.asked[0]
        assert "cooperate" in query
        assert "64" not in query, "the question is about an obligation, not an article number"

    async def test_and_quotes_what_came_back(self, session, case_id):
        corpus = _Corpus([COOPERATION])
        request = await _sent_request(session, case_id, days_ago=44)
        escalation, reason = await _climb_to(session, case_id, request, 3, regulation=corpus)
        assert escalation is not None, reason
        assert "Article 64(6)" in escalation.body
        assert escalation.provenance["citations"] == ["7f3ac21"]

    async def test_a_gentle_rung_never_asks_at_all(self, session, case_id):
        """Opening a first chase with a legal provision reads as a threat over
        an administrative slip, and spends the escalation the later rungs need."""
        corpus = _Corpus([COOPERATION])
        request = await _sent_request(session, case_id, days_ago=44)
        await _climb_to(session, case_id, request, 2, regulation=corpus)
        assert corpus.asked == []

    async def test_the_first_reminder_never_asks_at_all(self, session, case_id):
        corpus = _Corpus([COOPERATION])
        request = await _sent_request(session, case_id)
        await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id, regulation=corpus)
        assert corpus.asked == []

    async def test_with_no_corpus_the_second_reminder_still_goes_out(self, session, case_id):
        # A deployment with no corpus still needs to chase. The letter is the
        # same letter, without the paragraph quoting the obligation.
        request = await _sent_request(session, case_id, days_ago=44)
        first, _ = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        await _mark_sent(session, first, days_ago=20)
        second, reason = await service.draft_reminder(session, uuid.UUID(str(case_id)), request.id)
        assert second is not None, reason
        assert second.provenance["citations"] == []
        assert "Article" not in second.body


class TestStoppingTheClock:
    async def test_an_extension_moves_the_rungs_and_keeps_its_reason(self, session, case_id):
        from app.investigation import clocks

        request = await _sent_request(session, case_id, days_ago=25)
        updated, reason = await service.grant_extension(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            GrantExtensionBody(until=date.today() + timedelta(days=14), reason="Agreed by phone."),
            actor="tester",
        )
        assert updated is not None, reason
        await session.commit()
        standing = await clocks.for_case(session, uuid.UUID(str(case_id)))
        assert standing[0].state is ResponseState.AWAITING
        assert standing[0].extension_reason == "Agreed by phone."

    async def test_an_extension_into_the_past_is_refused(self, session, case_id):
        request = await _sent_request(session, case_id)
        updated, reason = await service.grant_extension(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            GrantExtensionBody(until=date.today() - timedelta(days=1), reason="…"),
            actor="tester",
        )
        assert updated is None
        assert "future" in reason

    async def test_an_extension_needs_a_reason(self):
        with pytest.raises(ValueError):
            GrantExtensionBody(until=date.today() + timedelta(days=7), reason="")

    async def test_a_deferral_changes_no_state(self, session, case_id):
        from app.investigation import clocks

        request = await _sent_request(session, case_id, days_ago=25)
        before = (await clocks.for_case(session, uuid.UUID(str(case_id))))[0].state
        await service.defer_response_flag(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            DeferFlagBody(until=date.today() + timedelta(days=7), reason="Chasing their agent."),
            actor="tester",
        )
        await session.commit()
        after = (await clocks.for_case(session, uuid.UUID(str(case_id))))[0]
        assert after.state is before
        assert after.snoozed
        assert after.actionable, "a deferred job is still a job, and still in the counts"

    async def test_a_recorded_contact_goes_on_the_file(self, session, case_id):
        from sqlalchemy import select

        request = await _sent_request(session, case_id)
        await service.record_contact(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            RecordContactBody(
                occurred_on=date.today(),
                note="Telephone call with the finance manager; registers being extracted.",
            ),
            actor="tester",
        )
        await session.commit()
        letters = (
            (
                await session.execute(
                    select(Correspondence).where(
                        Correspondence.case_id == uuid.UUID(str(case_id)),
                        Correspondence.origin == CorrespondenceOrigin.RECORDED,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(letters) == 1
        assert letters[0].kind is CorrespondenceType.TAXPAYER_REPLY
        assert "finance manager" in letters[0].body

    async def test_a_call_that_settled_no_date_buys_no_time(self, session, case_id):
        from app.investigation import clocks

        request = await _sent_request(session, case_id, days_ago=25)
        await service.record_contact(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            RecordContactBody(occurred_on=date.today(), note="Left a message."),
            actor="tester",
        )
        await session.commit()
        standing = (await clocks.for_case(session, uuid.UUID(str(case_id))))[0]
        assert standing.state is ResponseState.RUNG_DUE
        assert standing.rung == 1
        assert not standing.extended

    async def test_a_call_that_agreed_a_date_is_an_extension(self, session, case_id):
        from app.investigation import clocks

        request = await _sent_request(session, case_id, days_ago=25)
        await service.record_contact(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            RecordContactBody(
                occurred_on=date.today(),
                note="Agreed they would send the register.",
                new_date=date.today() + timedelta(days=14),
            ),
            actor="tester",
        )
        await session.commit()
        standing = (await clocks.for_case(session, uuid.UUID(str(case_id))))[0]
        assert standing.extended
        assert standing.state is ResponseState.AWAITING


class TestThroughTheApi:
    async def test_the_case_serves_a_clock_per_request(self, client, session, case_id):
        await _sent_request(session, case_id, number="REQ-001", days_ago=44)
        await _sent_request(session, case_id, number="REQ-002", days_ago=5)
        rows = (await client.get(f"/api/cases/{case_id}/investigation/response")).json()
        assert {row["request_number"] for row in rows} == {"REQ-001", "REQ-002"}
        assert all("calendar days" in row["standard"] for row in rows)

    async def test_drafting_a_reminder(self, client, session, case_id):
        request = await _sent_request(session, case_id)
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/reminder", json={}
        )
        assert posted.status_code == 201, posted.text
        assert posted.json()["status"] == "DRAFT"

    async def test_a_reminder_with_nothing_to_chase_is_refused_with_a_reason(self, client, session, case_id):
        request = await _sent_request(session, case_id, items=())
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/reminder", json={}
        )
        assert posted.status_code == 409
        assert posted.json()["detail"], "a refusal without a reason is not an answer"

    async def test_granting_an_extension_returns_the_moved_clock(self, client, session, case_id):
        request = await _sent_request(session, case_id, days_ago=25)
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/extension",
            json={"until": (date.today() + timedelta(days=14)).isoformat(), "reason": "Agreed."},
        )
        assert posted.status_code == 200, posted.text
        assert posted.json()[0]["state"] == "AWAITING"
        assert posted.json()[0]["extended_to"]

    async def test_deferring_returns_the_same_state(self, client, session, case_id):
        request = await _sent_request(session, case_id, days_ago=25)
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/defer",
            json={"until": (date.today() + timedelta(days=7)).isoformat(), "reason": "Chasing."},
        )
        assert posted.status_code == 200, posted.text
        assert posted.json()[0]["state"] == "RUNG_DUE"
        assert posted.json()[0]["snoozed_until"]
