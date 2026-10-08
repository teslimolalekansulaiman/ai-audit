"""A case opened before its trade was known.

The registration form lets a case open with no business activity, because a
case is sometimes raised before anybody knows the sector. Every reading is
asked against it - whether a purchase was for the taxable activity, whether a
receipt was for a supply the business makes, whether what it buys fits what it
sells - so a case without one had every reading asked of a business with no
trade. Nothing said so before the round, and nothing let the activity be
recorded afterwards: the only remedy was to open the case again.

A workbook can carry a sheet describing the business in the taxpayer's own
words. That is not read into the registration: which registered division those
words are is a judgement, and the auditor is the one asked to make it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.investigation.enums import EventType
from app.investigation.models import InvestigationEvent
from app.investigation.pending import _WHERE_IS, Kind, Where, what_is_pending

pytestmark = pytest.mark.anyio


@pytest.fixture
async def bare_case(client, case_payload) -> str:
    """A case on a taxpayer registered with no activity, as the form allows."""
    payload = {**case_payload, "taxpayer": {**case_payload["taxpayer"], "activity_codes": []}}
    response = await client.post("/api/cases", json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["taxpayer"]["activity_codes"] == []
    return response.json()["id"]


async def _pending(client, case_id: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/pending")
    assert response.status_code == 200, response.text
    return response.json()


async def _events(case_id: str) -> list[InvestigationEvent]:
    import uuid

    from app.db import SessionLocal

    async with SessionLocal() as session:
        return list(
            (
                await session.execute(
                    select(InvestigationEvent).where(
                        InvestigationEvent.case_id == uuid.UUID(case_id),
                        InvestigationEvent.event_type == EventType.ACTIVITY_RECORDED,
                    )
                )
            )
            .scalars()
            .all()
        )


class TestTheAuditorIsToldBeforeTheRound:
    async def test_a_taxpayer_with_no_activity_is_outstanding(self, client, bare_case):
        body = await _pending(client, bare_case)
        facts = [item for item in body["items"] if item["kind"] == Kind.CASE_FACT.value]

        assert len(facts) == 1
        assert "business activity" in facts[0]["label"]
        assert "rule 16" in facts[0]["unlocks"]
        assert facts[0]["settle_at"] == Where.CASE_DETAILS.value
        assert facts[0]["settled_on"] == _WHERE_IS[Where.CASE_DETAILS]

    async def test_it_does_not_stop_the_round(self, client, bare_case):
        """The readings still run, and say what they could not establish."""
        body = await _pending(client, bare_case)
        assert body["may_run"] is True
        assert not any(item["blocks_the_round"] for item in body["items"])

    async def test_a_registered_taxpayer_has_nothing_outstanding_about_it(self, client, case_id):
        body = await _pending(client, case_id)
        assert not [item for item in body["items"] if item["kind"] == Kind.CASE_FACT.value]

    async def test_it_leads_the_readings_whatever_they_count(self, session):
        """A reading settled before the activity was recorded was settled for a
        business with no trade, so the activity comes first even beside a queue
        of sixty."""
        from app.investigation import pending

        facts = pending.Outstanding(kind=Kind.CASE_FACT, label="activity", waiting=1)
        readings = pending.Outstanding(kind=Kind.READING, label="accounts", waiting=60)
        ordered = sorted(
            (readings, facts), key=lambda item: (pending._RANK[item.kind], -item.waiting, item.label)
        )
        assert ordered[0] is facts

    async def test_with_nothing_else_waiting_it_is_what_is_waiting(self, client, bare_case, session):
        import uuid

        found = await what_is_pending(session, uuid.UUID(bare_case))
        assert [item.kind for item in found.items] == [Kind.CASE_FACT]
        assert not found.settled


class TestRecordingIt:
    async def test_the_activity_is_recorded_from_the_case(self, client, bare_case):
        response = await client.put(
            f"/api/cases/{bare_case}/taxpayer/activities",
            json={"activity_codes": ["41", "43"]},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["taxpayer"]["activity_codes"] == ["41", "43"]

        reread = (await client.get(f"/api/cases/{bare_case}")).json()
        assert reread["taxpayer"]["activity_codes"] == ["41", "43"]

    async def test_once_recorded_it_is_no_longer_outstanding(self, client, bare_case):
        await client.put(f"/api/cases/{bare_case}/taxpayer/activities", json={"activity_codes": ["41"]})
        body = await _pending(client, bare_case)
        assert not [item for item in body["items"] if item["kind"] == Kind.CASE_FACT.value]

    async def test_the_change_is_on_the_case_history_with_who_made_it(self, client, bare_case):
        """A reading confirmed before it was asked of a different trade."""
        await client.put(
            f"/api/cases/{bare_case}/taxpayer/activities",
            json={"activity_codes": ["41"]},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        events = await _events(bare_case)

        assert len(events) == 1
        assert events[0].detail == {"activities": "41", "before": "none"}
        assert events[0].actor == "s.aljuhani@zatca.test"

    async def test_saying_the_same_thing_again_records_nothing(self, client, bare_case):
        for _ in range(2):
            response = await client.put(
                f"/api/cases/{bare_case}/taxpayer/activities", json={"activity_codes": ["41"]}
            )
            assert response.status_code == 200, response.text
        assert len(await _events(bare_case)) == 1

    async def test_a_code_outside_the_catalogue_is_refused(self, client, bare_case):
        response = await client.put(
            f"/api/cases/{bare_case}/taxpayer/activities", json={"activity_codes": ["CONSTRUCTION"]}
        )
        assert response.status_code == 422
        reread = (await client.get(f"/api/cases/{bare_case}")).json()
        assert reread["taxpayer"]["activity_codes"] == []

    async def test_a_case_that_does_not_exist_is_not_found(self, client):
        response = await client.put(
            "/api/cases/00000000-0000-0000-0000-000000000000/taxpayer/activities",
            json={"activity_codes": ["41"]},
        )
        assert response.status_code == 404
