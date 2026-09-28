"""The response clock, read off the database and served on the caseload.

The arithmetic is tested against stated facts elsewhere. What is tested here is
the half that could be wrong without the arithmetic ever being wrong: whether
the right rows are counted, whether a drafted reminder is mistaken for a sent
one, and whether a case nobody has written to comes back as "no state" rather
than as something that looks fine.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.documents import DocumentKind
from app.investigation import clocks
from app.investigation.enums import (
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    RequestItemStatus,
    RequestStatus,
)
from app.investigation.models import Correspondence, RequestItem, TaxpayerRequest
from app.investigation.sla import Audience, Ladder, ResponseState, Tone

pytestmark = pytest.mark.anyio

#: The two-rung ladder every day count in this file was written against.
STANDARD = Ladder.build([(20, Tone.GENTLE, Audience.TAXPAYER), (40, Tone.GENTLE, Audience.TAXPAYER)], 60)


def _ago(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def _request(
    session,
    case_id,
    *,
    number: str = "REQ-001",
    status: RequestStatus = RequestStatus.SENT,
    sent_days_ago: int | None = 10,
    items: tuple[RequestItemStatus, ...] = (RequestItemStatus.OUTSTANDING,) * 3,
    **columns,
) -> TaxpayerRequest:
    request = TaxpayerRequest(
        case_id=uuid.UUID(str(case_id)),
        request_number=number,
        status=status,
        sent_at=_ago(sent_days_ago) if sent_days_ago is not None else None,
        **columns,
    )
    session.add(request)
    await session.flush()
    for position, item_status in enumerate(items):
        session.add(
            RequestItem(
                request_id=request.id,
                document_kind=DocumentKind.BANK_STATEMENT,
                description=f"Item {position + 1}",
                status=item_status,
            )
        )
    await session.commit()
    return request


async def _reminder(
    session,
    case_id,
    request: TaxpayerRequest,
    number: int,
    *,
    days_ago: int = 5,
    status: CorrespondenceStatus = CorrespondenceStatus.SENT,
) -> None:
    session.add(
        Correspondence(
            case_id=uuid.UUID(str(case_id)),
            request_id=request.id,
            kind=CorrespondenceType.FOLLOW_UP_REQUEST,
            status=status,
            origin=CorrespondenceOrigin.COMPOSED,
            reminder_number=number,
            sent_at=_ago(days_ago) if status is CorrespondenceStatus.SENT else None,
            subject=f"Reminder {number}",
            body="...",
        )
    )
    await session.commit()


async def _state(session, case_id) -> ResponseState | None:
    found = await clocks.headline(session, [uuid.UUID(str(case_id))], ladder=STANDARD)
    clock = found.get(uuid.UUID(str(case_id)))
    return clock.state if clock else None


class TestWhatTheRowShows:
    async def test_a_case_nobody_wrote_to_has_no_clock_at_all(self, session, case_id):
        # Absent, not present-and-reassuring. The caseload renders this as a
        # dash; a badge here would be a pass on a question nobody asked.
        assert await _state(session, case_id) is None

    async def test_a_request_inside_the_standard_is_only_awaiting(self, session, case_id):
        await _request(session, case_id, sent_days_ago=10)
        assert await _state(session, case_id) is ResponseState.AWAITING

    async def test_past_the_first_threshold_a_reminder_is_due(self, session, case_id):
        await _request(session, case_id, sent_days_ago=25)
        assert await _state(session, case_id) is ResponseState.RUNG_DUE

    async def test_a_sent_reminder_settles_the_rung_it_answers(self, session, case_id):
        request = await _request(session, case_id, sent_days_ago=25)
        await _reminder(session, case_id, request, 1)
        assert await _state(session, case_id) is ResponseState.RUNG_SENT

    async def test_a_drafted_reminder_settles_nothing(self, session, case_id):
        # A letter sitting in the composer has not reached the taxpayer, and
        # treating it as sent silences the rung that is asking for it to be.
        request = await _request(session, case_id, sent_days_ago=25)
        await _reminder(session, case_id, request, 1, status=CorrespondenceStatus.DRAFT)
        assert await _state(session, case_id) is ResponseState.RUNG_DUE

    async def test_an_unnumbered_follow_up_is_not_counted_as_a_reminder(self, session, case_id):
        # The defect that made the column necessary: an auditor writing to the
        # taxpayer about something else produces a follow-up letter, and a
        # count of follow-ups would read it as the first reminder.
        request = await _request(session, case_id, sent_days_ago=25)
        session.add(
            Correspondence(
                case_id=uuid.UUID(str(case_id)),
                request_id=request.id,
                kind=CorrespondenceType.FOLLOW_UP_REQUEST,
                status=CorrespondenceStatus.SENT,
                origin=CorrespondenceOrigin.COMPOSED,
                sent_at=_ago(3),
                subject="Corrected template attached",
                body="...",
            )
        )
        await session.commit()
        assert await _state(session, case_id) is ResponseState.RUNG_DUE

    async def test_everything_received_reads_as_received(self, session, case_id):
        await _request(session, case_id, sent_days_ago=30, items=(RequestItemStatus.RECEIVED,) * 3)
        assert await _state(session, case_id) is ResponseState.RECEIVED

    async def test_a_withdrawn_item_is_not_evidence_of_silence(self, session, case_id):
        # Withdrawn counts in neither the numerator nor the denominator: an ask
        # the auditor took back is not something the taxpayer failed to send.
        await _request(
            session,
            case_id,
            sent_days_ago=30,
            items=(RequestItemStatus.RECEIVED, RequestItemStatus.RECEIVED, RequestItemStatus.WITHDRAWN),
        )
        assert await _state(session, case_id) is ResponseState.RECEIVED

    async def test_an_insufficient_item_is_still_outstanding(self, session, case_id):
        await _request(
            session,
            case_id,
            sent_days_ago=10,
            items=(RequestItemStatus.RECEIVED, RequestItemStatus.RECEIVED, RequestItemStatus.INSUFFICIENT),
        )
        found = await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        assert found[0].state is ResponseState.PARTIAL
        assert (found[0].outstanding, found[0].total) == (1, 3)

    async def test_a_drafted_request_has_no_clock(self, session, case_id):
        await _request(session, case_id, status=RequestStatus.DRAFT, sent_days_ago=None)
        assert await _state(session, case_id) is ResponseState.NONE

    async def test_a_sent_request_with_no_date_says_which_field_stopped_it(self, session, case_id):
        await _request(session, case_id, sent_days_ago=None)
        found = await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        assert found[0].state is ResponseState.SENT_DATE_UNKNOWN
        assert found[0].days is None
        assert found[0].field == "sent_at"


class TestACaseWithMoreThanOneRequest:
    async def test_every_request_keeps_its_own_clock(self, session, case_id):
        await _request(session, case_id, number="REQ-001", sent_days_ago=44)
        await _request(session, case_id, number="REQ-002", sent_days_ago=5)
        found = await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        assert {c.request_number for c in found} == {"REQ-001", "REQ-002"}
        assert {c.days for c in found} == {44, 5}

    async def test_the_row_shows_the_worst_of_them(self, session, case_id):
        await _request(session, case_id, number="REQ-001", sent_days_ago=5)
        await _request(session, case_id, number="REQ-002", sent_days_ago=44)
        found = await clocks.headline(session, [uuid.UUID(str(case_id))], ladder=STANDARD)
        clock = found[uuid.UUID(str(case_id))]
        assert clock.request_number == "REQ-002"
        assert clock.state is ResponseState.RUNG_DUE

    async def test_a_second_request_during_the_investigation_has_its_own_ladder(self, session, case_id):
        # The case is past requesting documents; the additional ask still runs
        # its own clock, which is the whole reason the clock is not on the case.
        opening = await _request(session, case_id, number="REQ-001", sent_days_ago=70)
        await _reminder(session, case_id, opening, 1, days_ago=50)
        await _reminder(session, case_id, opening, 2, days_ago=30)
        await _request(session, case_id, number="REQ-002", sent_days_ago=22)

        found = {
            c.request_number: c
            for c in await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        }
        assert found["REQ-001"].state is ResponseState.DECISION_DUE
        assert found["REQ-002"].state is ResponseState.RUNG_DUE


class TestStoppingTheClock:
    async def test_an_extension_takes_the_job_off_the_auditor(self, session, case_id):
        await _request(
            session,
            case_id,
            sent_days_ago=25,
            extension_until=date.today() + timedelta(days=14),
            extension_reason="Agreed by telephone with the finance manager.",
        )
        found = await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        assert found[0].state is ResponseState.AWAITING
        assert found[0].extended
        assert found[0].extension_reason

    async def test_a_snooze_defers_the_interruption_and_not_the_state(self, session, case_id):
        request = await _request(
            session,
            case_id,
            sent_days_ago=63,
            snoozed_until=date.today() + timedelta(days=7),
            snooze_reason="Waiting on the taxpayer's agent.",
        )
        await _reminder(session, case_id, request, 1, days_ago=43)
        await _reminder(session, case_id, request, 2, days_ago=23)
        found = await clocks.for_case(session, uuid.UUID(str(case_id)), ladder=STANDARD)
        assert found[0].state is ResponseState.DECISION_DUE, (
            "a deferred interruption is still an open decision; the case keeps its place in the counts"
        )
        assert found[0].snoozed
        assert found[0].actionable


class TestTheCaseloadServesIt:
    async def test_a_case_with_no_request_serves_a_null_response(self, client, case_id):
        rows = (await client.get("/api/cases")).json()
        row = next(r for r in rows if r["id"] == case_id)
        assert row["response"] is None

    async def test_the_row_carries_the_state_the_day_count_and_the_standard(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=25)
        rows = (await client.get("/api/cases")).json()
        response = next(r for r in rows if r["id"] == case_id)["response"]
        assert response["state"] == "RUNG_DUE"
        assert response["rung"] == 1
        assert response["days"] == 25
        assert response["actionable"] is True
        assert "calendar days" in response["standard"], (
            "the standard travels with the state so no screen can render it as a statutory period"
        )

    async def test_a_missing_day_count_is_served_as_null_and_never_as_zero(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=None)
        rows = (await client.get("/api/cases")).json()
        response = next(r for r in rows if r["id"] == case_id)["response"]
        assert response["days"] is None
        assert response["reason"]
        assert response["field"] == "sent_at"

    async def test_the_needs_action_filter_keeps_only_the_jobs(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=25)
        rows = (await client.get("/api/cases", params={"needs_action": True})).json()
        assert [r["id"] for r in rows] == [case_id]

    async def test_and_drops_a_case_that_is_merely_waiting(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=5)
        rows = (await client.get("/api/cases", params={"needs_action": True})).json()
        assert rows == []

    async def test_a_case_with_no_request_is_never_a_job(self, client, case_id):
        rows = (await client.get("/api/cases", params={"needs_action": True})).json()
        assert rows == []

    async def test_the_state_filter_selects_one_rung(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=25)
        assert (await client.get("/api/cases", params={"response": "RUNG_DUE"})).json()[0]["id"] == case_id
        assert (await client.get("/api/cases", params={"response": "AWAITING"})).json() == []

    async def test_the_case_itself_carries_the_same_state(self, client, session, case_id):
        await _request(session, case_id, sent_days_ago=25)
        one = (await client.get(f"/api/cases/{case_id}")).json()
        assert one["response"]["state"] == "RUNG_DUE"

    async def test_both_clocks_are_served_and_they_are_different_clocks(self, client, session, case_id):
        # Days-since-update counts our silence; the response clock counts
        # theirs. A screen showing one of them cannot say which it has.
        await _request(session, case_id, sent_days_ago=25)
        row = (await client.get(f"/api/cases/{case_id}")).json()
        assert row["days_since_status_update"] == 0
        assert row["response"]["days"] == 25


class TestTheLadderCanEnd:
    async def test_a_case_can_be_closed(self, client, case_id):
        moved = await client.patch(f"/api/cases/{case_id}/status", json={"status": "CASE_CLOSED"})
        assert moved.status_code == 200, moved.text
        assert moved.json()["status_label"] == "Closed"

    async def test_closing_is_not_something_the_investigation_does_on_its_own(self):
        from app.services import INVESTIGATION_MILESTONES

        assert all(status.name != "CASE_CLOSED" for status, _ in INVESTIGATION_MILESTONES.values()), (
            "closing an audit is a decision somebody makes, not a milestone it passes"
        )
