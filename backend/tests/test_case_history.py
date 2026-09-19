"""What the case history has to carry.

The history answers "how did this case reach that conclusion", asked by
somebody who was not there. For a long time it answered it about the engine and
barely at all about the person: every flag raised, every round run, every
recommendation proposed - and nothing about the auditor accepting fourteen of
fifteen Criticals with a reason, confirming what a model read out of an email,
changing what document a worksheet is, or throwing the analysis away and
starting again.

The failure mode is silence, which is why these tests exist. A missing event
raises nothing, breaks nothing and passes every other test in the suite; the
only thing that catches it is asking, directly, whether the line is there.
"""

import re
import uuid
from pathlib import Path

import pytest

from app.investigation.enums import EventType

pytestmark = pytest.mark.anyio

_APP = Path(__file__).resolve().parents[1] / "app"


def _written() -> set[str]:
    """Every EventType member some line of the application actually writes."""
    found: set[str] = set()
    for path in _APP.rglob("*.py"):
        if path.name == "enums.py":
            continue
        found |= set(re.findall(r"EventType\.([A-Z_]+)", path.read_text()))
    return found


class TestEveryDeclaredKindIsUsed:
    def test_no_event_type_is_declared_and_never_written(self):
        """ROUND_STARTED and REQUEST_CLOSED sat here unwritten from the first
        migration, so the history showed rounds completing that had never begun
        and requests that ran their course in silence. A declared kind nobody
        writes is a step somebody meant to record and did not."""
        unwritten = sorted(e.value for e in EventType if e.value not in _written())
        assert not unwritten, (
            f"declared but never recorded: {unwritten}. Either write the event where that "
            "step happens, or remove the kind - a name for something the history never says."
        )


async def _timeline(client, case_id: str) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/timeline")
    assert response.status_code == 200, response.text
    return response.json()["entries"]


def _kinds(entries: list[dict]) -> set[str]:
    return {entry["event_type"] for entry in entries}


class TestTheEngineSaysWhatItDid:
    async def test_a_round_says_it_started_as_well_as_finished(self, client, investigated):
        """A round that fails halfway leaves only its start, and that is exactly
        the case somebody needs the history for."""
        kinds = _kinds(await _timeline(client, investigated))
        assert "ROUND_STARTED" in kinds
        assert "ROUND_COMPLETED" in kinds

    async def test_assigning_a_worksheet_is_not_recorded_as_an_upload(self, client, investigated):
        """Nothing arrived; somebody decided what had. The two were one kind,
        so a case that reclassified a register read as one that received it
        twice."""
        entries = await _timeline(client, investigated)
        uploads = [e for e in entries if e["event_type"] == "DOCUMENT_UPLOADED"]
        assigns = [e for e in entries if e["event_type"] == "SHEET_ASSIGNED"]
        assert uploads, "attaching a workbook still records an upload"
        assert all("assigned" not in e["title"] for e in uploads)
        assert all("assigned" in e["title"] for e in assigns)


class TestTheAuditorsOwnDecisions:
    """The half a reviewer is there to check."""

    async def test_accepting_an_exception_records_the_reason_given(self, client, investigated):
        log = (await client.get(f"/api/cases/{investigated}/investigation/exceptions")).json()
        target = log["exceptions"][0]
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/exceptions/{target['id']}",
            json={
                "status": "ACCEPTED",
                "owner": "Sara Al-Juhani",
                "note": "Explained by the cancelled Aramco contract; evidence on file.",
            },
        )
        assert response.status_code == 200, response.text

        decided = [e for e in await _timeline(client, investigated) if e["event_type"] == "EXCEPTION_DECIDED"]
        assert len(decided) == 1
        assert target["rule_id"] in decided[0]["title"]
        # The reason is the disposition. An acceptance without one is not
        # something anybody can review later.
        assert "Aramco" in decided[0]["detail"]["reason"]

    async def test_one_decision_about_a_cause_is_one_line_not_one_per_row(self, client, investigated):
        """A consolidated issue can cover 156 transactions. Writing the decision
        out 156 times would bury every other decision made that day."""
        log = (await client.get(f"/api/cases/{investigated}/investigation/exceptions")).json()
        issue = max(log["issues"], key=lambda i: len(i["member_ids"]))
        assert len(issue["member_ids"]) > 1, "needs an issue covering more than one row"

        response = await client.patch(
            f"/api/cases/{investigated}/investigation/issues/{issue['key']}",
            json={"status": "RESOLVED", "owner": "Sara Al-Juhani", "note": "Corrected at source."},
        )
        assert response.status_code == 200, response.text

        decided = [e for e in await _timeline(client, investigated) if e["event_type"] == "EXCEPTION_DECIDED"]
        assert len(decided) == 1
        assert decided[0]["detail"]["transactions"] == len(issue["member_ids"])

    async def test_confirming_what_an_email_asked_for_is_a_step(self, client, case_id):
        """Nothing a model reads counts until an auditor confirms it, so this is
        the moment the case gained an ask - and the moment a green completeness
        screen started being possible."""
        await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/sent",
            data={
                "subject": "VAT audit - documents required",
                "body": "Please provide the sales register for the period.",
                "recipient": "finance@taxpayer.example",
            },
        )
        letters = (await client.get(f"/api/cases/{case_id}/investigation/correspondence")).json()
        letter = letters["items"][0]

        # Opening the review is what proposes a reading; confirming one that
        # was never proposed is refused, which is the gate working.
        await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")

        response = await client.post(
            f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter['id']}/confirm",
            json={
                "items": [{"what": "The sales register for the period"}],
                "confirmed_by": "Auditor",
            },
        )
        assert response.status_code == 200, response.text

        confirmed = [e for e in await _timeline(client, case_id) if e["event_type"] == "READING_CONFIRMED"]
        assert len(confirmed) == 1
        assert confirmed[0]["detail"]["items"] == 1

    async def test_clearing_the_analysis_explains_the_round_numbering(self, client, investigated):
        """Without this the rounds restart from one with nothing saying why. It
        also has to survive its own reset - the event is written about a case
        whose events are being deleted."""
        response = await client.delete(f"/api/cases/{investigated}/investigation/rounds")
        assert response.status_code in (200, 204), response.text

        cleared = [e for e in await _timeline(client, investigated) if e["event_type"] == "ANALYSIS_CLEARED"]
        assert len(cleared) == 1, "the reset deleted its own record of itself"
        assert cleared[0]["detail"]["rounds"] >= 1


class TestTheSweepSaysItLooked:
    async def test_an_empty_corpus_is_recorded_rather_than_passed_over(self, client, investigated):
        """ "We looked and the corpus is empty" and "nobody looked" are different
        states of a case, and a finding with no regulatory basis reads
        differently depending on which it was.

        The round works the corpus itself, so the record is there without
        anyone asking for it - which is the stronger form of the same
        guarantee. It used to take an explicit sweep to produce this, and a
        case nobody thought to sweep was indistinguishable from a clean one.
        """
        swept = [e for e in await _timeline(client, investigated) if e["event_type"] == "REGULATORY_SWEEP"]
        assert swept, "the round should have recorded that it looked"
        assert all(e["detail"]["articles_screened"] == 0 for e in swept)


class TestTheHistoryIsScopedToItsCase:
    async def test_events_do_not_leak_between_cases(self, client, investigated, case_payload):
        """Every event carries a case id and the timeline filters on it. Worth
        stating: an audit trail that shows another taxpayer's steps is worse
        than one that shows none."""
        case_payload["taxpayer"]["tin"] = "3087654399"
        case_payload["taxpayer"]["vat_number"] = "308765439900103"
        other = (await client.post("/api/cases", json=case_payload)).json()["id"]

        assert await _timeline(client, investigated), "the worked case has history"
        assert await _timeline(client, other) == []
        assert uuid.UUID(other) != uuid.UUID(investigated)
