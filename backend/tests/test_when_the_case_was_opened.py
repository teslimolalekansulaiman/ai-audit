"""The day a case was opened, which is not always the day it was typed in.

A case raised on Sunday and entered on Tuesday is two days old, not none. Until
now the platform had no way to say so: `created_at` was set to the moment of the
POST and nothing could move it, so every clock on the case - how long it has
been open, what the caseload sorts by, what the report prints as the audit
creation date - counted from when somebody found time to do the data entry.

What is pinned here is that the date moves everything that should move with it,
and nothing that should not.

**One moment, not three.** `created_at`, `last_status_update_at` and the opening
status event all take it. A case backdated to March whose history says "opened
today" is a case whose own trail contradicts its header, and the history tab is
the first place anybody looks.

**The number follows the year it was opened in.** A case opened in December and
registered in January is a December case, and VAT-2026-00001 sitting above a
2025 opening date is the first thing a reader would query.

**Never the future.** `age_in_days` floors at zero, so a case opened tomorrow
would report as opened today - a wrong answer that looks like a right one, which
is the shape of failure this codebase refuses everywhere else.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

pytestmark = pytest.mark.usefixtures("clean_tables")


def _payload(case_payload: dict, **fields) -> dict:
    return {**case_payload, **fields}


class TestTheDateIsTheAuditorsToGive:
    async def test_a_case_opens_today_when_nothing_says_otherwise(self, client, case_payload):
        response = await client.post("/api/cases", json=case_payload)
        assert response.status_code == 201, response.text
        opened = datetime.fromisoformat(response.json()["created_at"])
        assert opened.astimezone(UTC).date() == datetime.now(UTC).date()

    async def test_a_case_can_be_opened_on_an_earlier_day(self, client, case_payload):
        when = (datetime.now(UTC).date() - timedelta(days=45)).isoformat()
        response = await client.post("/api/cases", json=_payload(case_payload, created_on=when))
        assert response.status_code == 201, response.text
        opened = datetime.fromisoformat(response.json()["created_at"]).astimezone(UTC)
        assert opened.date() == date.fromisoformat(when)

    async def test_the_future_is_refused(self, client, case_payload):
        """`age_in_days` floors at zero, so a case opened tomorrow would read as
        opened today. A wrong answer that looks like a right one is worse than
        an error."""
        when = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()
        response = await client.post("/api/cases", json=_payload(case_payload, created_on=when))
        assert response.status_code == 422, response.text
        assert "has not arrived yet" in response.text


class TestEverythingOnTheCaseCountsFromIt:
    async def test_the_opening_event_carries_the_same_moment(self, client, case_payload):
        """A case backdated to March whose history says "opened today"
        contradicts its own header, and the history tab is where somebody
        reconstructing the case looks first."""
        when = (datetime.now(UTC).date() - timedelta(days=30)).isoformat()
        created = (await client.post("/api/cases", json=_payload(case_payload, created_on=when))).json()

        events = (await client.get(f"/api/cases/{created['id']}/status-history")).json()
        assert events, "opening a case records the transition into it"
        first = datetime.fromisoformat(events[0]["changed_at"]).astimezone(UTC).date()
        assert first == date.fromisoformat(when)

    async def test_the_case_reads_as_that_many_days_quiet(self, client, case_payload):
        """`days_since_status_update` counts from the last status change, and
        opening the case is one - so a case opened 12 days ago has been quiet
        for 12 days, rather than for none because it was typed in today."""
        when = (datetime.now(UTC).date() - timedelta(days=12)).isoformat()
        created = (await client.post("/api/cases", json=_payload(case_payload, created_on=when))).json()
        assert created["days_since_status_update"] == 12

    async def test_the_number_follows_the_year_it_was_opened_in(self, client, case_payload):
        """A case opened in December and registered in January is a December
        case. Only where the server allocates the number - an auditor who typed
        one meant it."""
        last_year = date(datetime.now(UTC).year - 1, 12, 20).isoformat()
        payload = _payload(case_payload, created_on=last_year)
        payload.pop("case_number", None)
        created = (await client.post("/api/cases", json=payload)).json()
        assert created["case_number"].startswith(f"VAT-{datetime.now(UTC).year - 1}-")

    async def test_a_number_the_auditor_typed_is_left_alone(self, client, case_payload):
        last_year = date(datetime.now(UTC).year - 1, 12, 20).isoformat()
        payload = _payload(
            case_payload, created_on=last_year, case_number=f"VAT-{datetime.now(UTC).year}-09090"
        )
        created = (await client.post("/api/cases", json=payload)).json()
        assert created["case_number"] == f"VAT-{datetime.now(UTC).year}-09090"
