"""A request the auditor typed themselves still starts the response clock.

Everything about the service standard hangs on a `TaxpayerRequest`: the day
count, both reminder rungs, the decision at day 60, the caseload column that
says who is waiting. A request is built by the review - raise the asks, finish
it, send the letter the platform drafts - and that is the path the clock was
wired for.

An auditor who instead writes their own email and files it under "Record an
email you have sent" got a correspondence row and nothing else. So a case with
a request demonstrably out the door, sitting in its own sent list, reported that
nothing had been asked of the taxpayer - and went on reporting it. Eighty-eight
days, on the case that found this, with no reminder due and no clock running,
because the platform's position was that no request existed.

That is rule 2 arriving through the letters rather than through a check: a clock
that never ran and a taxpayer who answered on time draw the same empty screen,
and only one of them is the truth. The same defect was found and fixed once
already for the letters the platform composes - the comment above
`record_sent_correspondence`'s status update describes it exactly - and the fix
reached only the letters that carried a request. This is the other door.

Two shapes, because a letter that asks and a letter that chases are different
facts, and reading them the same way breaks whichever one is second:

* An opening or additional request **opens** a request, dated from the email.
* A follow-up **attaches** to the request it chases, as the next reminder rung.
  Opening one instead would date the ask to the day we complained about the
  silence, so a taxpayer chased at day 20 would read as asked that morning.

And what the opened request may claim is bounded: nobody itemised its asks, so
it says so rather than reporting nothing outstanding, which is the false pass
one layer up.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.investigation.enums import RequestStatus
from app.investigation.models import Correspondence, TaxpayerRequest

pytestmark = pytest.mark.usefixtures("clean_tables")


def _days_ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


async def _record(client, case_id: str, *, kind: str, days_ago: int, subject: str = "VAT audit"):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data={
            "subject": subject,
            "body": "Please send the documents listed below.",
            "recipient": "finance@taxpayer.example",
            "kind": kind,
            "sent_at": _days_ago(days_ago),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _clocks(client, case_id: str) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/response")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


class TestTheClockRunsFromWhatWasSent:
    async def test_a_recorded_request_opens_one(self, client, case_id):
        """The whole defect, in one assertion. Before this the answer was []."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=88)
        [clock] = await _clocks(client, case_id)
        assert clock["days"] == 88
        assert clock["state"] != "NONE"

    async def test_it_runs_from_the_date_on_the_email(self, client, case_id):
        """Not from the day it was filed. An auditor entering last quarter's
        letter today would otherwise reset a clock that has been running for
        months, which is the direction that hides a non-responder."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=45)
        [clock] = await _clocks(client, case_id)
        assert clock["days"] == 45

    async def test_at_eighty_eight_days_a_reminder_is_overdue(self, client, case_id):
        """And it is the *first* one, not the decision. Reaching day 60 without
        having chased twice is not a position this platform puts in front of an
        auditor, and that rule has to survive the clock arriving this way."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=88)
        [clock] = await _clocks(client, case_id)
        assert clock["state"] == "RUNG_DUE"
        assert clock["actionable"] is True

    async def test_the_request_is_marked_sent_not_drafted(self, client, case_id):
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=10)
        async with SessionLocal() as session:
            request = await session.scalar(
                select(TaxpayerRequest).where(TaxpayerRequest.case_id == uuid.UUID(case_id))
            )
        assert request is not None
        assert request.status is RequestStatus.SENT
        assert request.sent_at is not None

    async def test_the_letter_and_the_request_are_tied_together(self, client, case_id):
        """So the case file can answer which letter carried which ask, and so a
        reminder drafted later quotes the right one back."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=10)
        async with SessionLocal() as session:
            letter = await session.scalar(
                select(Correspondence).where(Correspondence.case_id == uuid.UUID(case_id))
            )
        assert letter is not None
        assert letter.request_id is not None


class TestWhatTheOpenedRequestMayClaim:
    async def test_it_reports_no_itemised_asks_rather_than_none_outstanding(self, client, case_id):
        """Nobody built items for it, so "0 of 0 outstanding" would say
        everything asked for has arrived - about a letter whose asks are in its
        own prose and nowhere else. The screen reads `total` to say so."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=5)
        [clock] = await _clocks(client, case_id)
        assert clock["total"] == 0
        assert clock["outstanding"] == 0

    async def test_no_items_does_not_read_as_answered(self, client, case_id):
        """The failure mode that would make this worse than silence. `_settled`
        falls back to the request's own status where it names no items, so an
        itemless request must not come back RECEIVED."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=5)
        [clock] = await _clocks(client, case_id)
        assert clock["state"] not in ("RECEIVED", "NONE")

    async def test_the_request_says_where_it_came_from(self, client, case_id):
        """An auditor finding REQ-001 on a case they did not open needs to know
        nobody built it item by item."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=5)
        async with SessionLocal() as session:
            request = await session.scalar(
                select(TaxpayerRequest).where(TaxpayerRequest.case_id == uuid.UUID(case_id))
            )
        assert "recorded as sent" in request.notes
        assert "not itemised" in request.notes


class TestAChaseIsNotAnAsk:
    async def test_a_follow_up_satisfies_the_rung_instead_of_opening_a_request(self, client, case_id):
        """The half that makes the feature usable rather than a trap. Without
        it: day 20 says "reminder due", the auditor sends one and records it,
        and the screen still says "reminder due" - forever."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=10)
        [before] = await _clocks(client, case_id)
        assert before["state"] == "RUNG_DUE"

        await _record(client, case_id, kind="FOLLOW_UP_REQUEST", days_ago=2)
        after = await _clocks(client, case_id)
        assert len(after) == 1, "a chase must not open a second request"
        assert after[0]["state"] == "RUNG_SENT"
        assert after[0]["rung"] == 1
        assert after[0]["reminders_sent"] == [1]

    async def test_the_chase_does_not_restart_the_day_count(self, client, case_id):
        """The reason a follow-up may not open a request of its own: the
        taxpayer's silence would be measured from the day we complained about
        it, and a 30-day non-responder would read as two days late."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=30)
        await _record(client, case_id, kind="FOLLOW_UP_REQUEST", days_ago=2)
        [clock] = await _clocks(client, case_id)
        assert clock["days"] == 30

    async def test_a_second_chase_takes_the_second_rung(self, client, case_id):
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=17)
        await _record(client, case_id, kind="FOLLOW_UP_REQUEST", days_ago=9)
        await _record(client, case_id, kind="FOLLOW_UP_REQUEST", days_ago=2)
        [clock] = await _clocks(client, case_id)
        assert clock["state"] == "RUNG_SENT"
        assert clock["rung"] == 2

    async def test_a_chase_with_nothing_to_chase_invents_no_request(self, client, case_id):
        """The platform has no record of the ask it refers to. Opening one would
        put a date on a letter nobody filed, which is the fabrication the whole
        engine refuses - so it stays unlinked and the screen says the clock is
        not running."""
        await _record(client, case_id, kind="FOLLOW_UP_REQUEST", days_ago=5)
        assert await _clocks(client, case_id) == []

    async def test_an_additional_request_opens_its_own(self, client, case_id):
        """Not a chase: nothing in it was asked for before, so it has its own
        date and its own ladder."""
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=50)
        await _record(client, case_id, kind="ADDITIONAL_REQUEST", days_ago=5)
        clocks = await _clocks(client, case_id)
        assert len(clocks) == 2
        assert sorted(clock["days"] for clock in clocks) == [5, 50]


class TestWhatIsNotARequest:
    async def test_a_findings_letter_starts_no_clock(self, client, case_id):
        """It reports an outcome rather than asking for evidence. A response
        standard on it would be counting a taxpayer's silence against a letter
        that asked them for nothing."""
        await _record(client, case_id, kind="FINDINGS_COMMUNICATION", days_ago=10)
        assert await _clocks(client, case_id) == []

    async def test_a_recorded_reply_starts_no_clock(self, client, case_id):
        """It travels the other way."""
        await _record(client, case_id, kind="TAXPAYER_REPLY", days_ago=10)
        assert await _clocks(client, case_id) == []


class TestTheNumberIsFree:
    """A REQ number derived from a count collides the moment they are not contiguous.

    The old allocator was `count + 1`, which is right only while the numbers run
    unbroken from one. It survived because requests were only ever built by the
    review, one at a time, in order. A recorded letter that opens one without
    anybody asking is exactly the traffic that breaks that assumption - and the
    failure is not cosmetic: `uq_request_number` refuses the insert, and the
    auditor loses the letter they were filing.
    """

    async def test_two_recorded_requests_get_two_numbers(self, client, case_id):
        await _record(client, case_id, kind="INFORMATION_REQUEST", days_ago=50)
        await _record(client, case_id, kind="ADDITIONAL_REQUEST", days_ago=5)
        async with SessionLocal() as session:
            numbers = (
                await session.execute(
                    select(TaxpayerRequest.request_number).where(
                        TaxpayerRequest.case_id == uuid.UUID(case_id)
                    )
                )
            ).scalars()
        assert sorted(numbers) == ["REQ-001", "REQ-002"]

    async def test_a_gap_in_the_numbers_does_not_collide(self, client, case_id):
        """The case the count got wrong. With REQ-001 and REQ-003 on the case,
        counting says the next is REQ-003, which is taken."""
        from app.investigation.enums import RequestStatus
        from app.investigation.service import _next_request_number

        async with SessionLocal() as session:
            for number in ("REQ-001", "REQ-003"):
                session.add(
                    TaxpayerRequest(
                        case_id=uuid.UUID(case_id),
                        request_number=number,
                        status=RequestStatus.DRAFT,
                    )
                )
            await session.commit()

        async with SessionLocal() as session:
            assert await _next_request_number(session, uuid.UUID(case_id)) == "REQ-004"

    async def test_a_number_that_is_not_ours_is_ignored_rather_than_parsed(self, client, case_id):
        """A request numbered by hand, or by an import, must not make the
        allocator throw - and must not be read as a number it is not."""
        from app.investigation.enums import RequestStatus
        from app.investigation.service import _next_request_number

        async with SessionLocal() as session:
            session.add(
                TaxpayerRequest(
                    case_id=uuid.UUID(case_id),
                    request_number="ADHOC-7",
                    status=RequestStatus.DRAFT,
                )
            )
            await session.commit()

        async with SessionLocal() as session:
            assert await _next_request_number(session, uuid.UUID(case_id)) == "REQ-001"
