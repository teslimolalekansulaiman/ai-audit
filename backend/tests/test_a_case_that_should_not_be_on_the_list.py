"""Removing an audit case, and knowing what that removes.

The caseload screen accumulated. Cases opened to try something out, cases
opened against the wrong taxpayer, cases abandoned halfway: every one of them
stayed on the list for ever, because the product could open a case and had no
way to end one. What follows is that gap closed, and the care the closing needs.

A case is not a row. Deleting one deletes the documents the taxpayer sent, the
rounds that read them, the issues those rounds raised, the findings an auditor
wrote and the record of the letters that went out. So the tests here are about
two things in roughly equal measure: that the delete actually removes all of it
and leaves nothing pointing at a case that no longer exists, and that what would
be removed is counted and reported *before* anybody confirms it.
"""

import uuid
from datetime import UTC, datetime

import pytest

pytestmark = pytest.mark.anyio


async def _counts(case_id: str) -> dict[str, int]:
    """Every table that hangs off a case, counted for that case alone.

    Read straight from the catalogue rather than from a list written out here.
    A hand-written list is a list that stops being true the next time a table is
    added, and the failure it would then hide - a new table left holding rows
    for a deleted case - is exactly what this is for.
    """
    from sqlalchemy import text

    from app.db import SessionLocal

    async with SessionLocal() as session:
        tables = (
            await session.execute(
                text(
                    "SELECT conrelid::regclass::text FROM pg_constraint "
                    "WHERE contype = 'f' AND confrelid = 'audit_cases'::regclass"
                )
            )
        ).scalars()
        found = {}
        for table in tables:
            query = text(f"SELECT count(*) FROM {table} WHERE case_id = :case")
            total = await session.scalar(query, {"case": case_id})
            if total:
                found[table] = int(total)
        return found


class TestWhatWouldGo:
    """The count that the confirmation is built out of."""

    async def test_a_case_nobody_has_worked_says_so(self, client, case_id):
        """A case opened this morning and left alone has nothing on it, and the
        screen should be able to say that rather than warn about a file that is
        empty. `untouched` is what lets the confirmation be one sentence instead
        of five zeroes."""
        body = (await client.get(f"/api/cases/{case_id}/removal")).json()

        assert body["untouched"] is True
        assert (body["documents"], body["rounds"], body["issues"], body["findings"]) == (0, 0, 0, 0)
        assert body["letters_sent"] == 0

    async def test_a_case_that_has_been_worked_counts_what_is_on_it(self, client, investigated):
        """Three workbooks and a round, so the numbers have to be real ones.
        The point of the preview is that an auditor about to delete a case with
        a round on it sees that before they confirm, not after."""
        body = (await client.get(f"/api/cases/{investigated}/removal")).json()

        assert body["untouched"] is False
        assert body["documents"] == 3
        assert body["rounds"] == 1
        assert body["issues"] > 0, "the demo pack carries planted faults; a round should raise something"

    async def test_it_names_the_case_and_the_taxpayer(self, client, case_id, case_payload):
        """So the dialog can say which case is about to go. A confirmation that
        says "delete this case?" is one an auditor can answer on the wrong row."""
        body = (await client.get(f"/api/cases/{case_id}/removal")).json()

        assert body["case_number"].startswith("VAT-")
        assert body["taxpayer"] == case_payload["taxpayer"]["name"]

    async def test_a_sent_letter_counts_and_a_draft_does_not(self, client, case_id):
        """The one number on the preview that is about somebody outside this
        system. A draft is the platform's own and deleting it costs nothing; a
        letter that went out is the only record of what the taxpayer was asked,
        and an auditor deleting that is entitled to be told."""
        from app.db import SessionLocal
        from app.investigation.enums import CorrespondenceStatus, CorrespondenceType
        from app.investigation.models import Correspondence

        def letter(**kwargs) -> Correspondence:
            return Correspondence(
                case_id=uuid.UUID(case_id),
                kind=CorrespondenceType.INFORMATION_REQUEST,
                subject="Information request",
                body="Please provide the following.",
                generated_body="Please provide the following.",
                **kwargs,
            )

        async with SessionLocal() as session:
            session.add(letter(status=CorrespondenceStatus.DRAFT))
            session.add(letter(status=CorrespondenceStatus.SENT, sent_at=datetime.now(UTC)))
            await session.commit()

        body = (await client.get(f"/api/cases/{case_id}/removal")).json()

        assert body["letters_sent"] == 1
        assert body["untouched"] is False

    async def test_an_unknown_case_is_not_found(self, client):
        assert (await client.get(f"/api/cases/{uuid.uuid4()}/removal")).status_code == 404

    async def test_nothing_is_removed_by_asking(self, client, investigated):
        """It is a read. Said out loud because the endpoint's whole job is to
        describe a destructive act, and a preview with a side effect would be
        the worst version of this feature rather than a smaller one."""
        before = await _counts(investigated)
        await client.get(f"/api/cases/{investigated}/removal")

        assert await _counts(investigated) == before
        assert (await client.get(f"/api/cases/{investigated}")).status_code == 200


class TestTheDelete:
    """That the file actually goes, and that nothing else does."""

    async def test_the_case_goes(self, client, case_id):
        assert (await client.delete(f"/api/cases/{case_id}")).status_code == 204
        assert (await client.get(f"/api/cases/{case_id}")).status_code == 404
        assert (await client.get("/api/cases")).json() == []

    async def test_a_worked_case_leaves_nothing_behind(self, client, investigated):
        """The one that matters. Twenty-six tables reference a case, and a row
        left in any of them is a row nothing can reach and nothing will ever
        clean up - the documents are the visible half, and the register rows,
        rule results and flag states underneath them are the half somebody only
        finds when a count somewhere else stops adding up."""
        assert await _counts(investigated), "the fixture should have left rows to delete"

        assert (await client.delete(f"/api/cases/{investigated}")).status_code == 204

        assert await _counts(investigated) == {}

    async def test_a_round_that_pinned_a_dataset_does_not_block_it(self, client, investigated):
        """`round_inputs` references `datasets` with ON DELETE RESTRICT, so that
        a dataset cannot be deleted out from under a round that reported on it.
        Deleting the case cascades into both tables at once, and Postgres checks
        a RESTRICT immediately rather than at the end of the statement - so
        without deleting the rounds first this succeeds or fails depending on
        which cascade the server runs first, which is not a thing to leave to
        chance in the one operation that cannot be undone."""
        from sqlalchemy import text

        from app.db import SessionLocal

        async with SessionLocal() as session:
            pinned = await session.scalar(
                text(
                    "SELECT count(*) FROM round_inputs i "
                    "JOIN investigation_rounds r ON r.id = i.round_id WHERE r.case_id = :case"
                ),
                {"case": investigated},
            )
        assert pinned, "the fixture's round should have pinned the datasets it read"

        assert (await client.delete(f"/api/cases/{investigated}")).status_code == 204

    async def test_the_other_cases_are_untouched(self, client, case_payload):
        """A delete is scoped to its case. Obvious, and worth a test, because
        every table it reaches is filtered by a case id and one missing filter
        would empty the caseload instead of one row of it."""
        # Two cases against the same taxpayer, which is the harder arrangement:
        # they share a taxpayer row, so a delete reaching one case through that
        # row would take the other with it.
        first = (await client.post("/api/cases", json=case_payload)).json()["id"]
        second = (await client.post("/api/cases", json=case_payload)).json()["id"]

        assert (await client.delete(f"/api/cases/{first}")).status_code == 204

        remaining = [case["id"] for case in (await client.get("/api/cases")).json()]
        assert remaining == [second]

    async def test_the_taxpayer_outlives_the_case(self, client, case_id):
        """`audit_cases.taxpayer_id` is ON DELETE RESTRICT, which is the schema
        saying the taxpayer registry is not a property of any one case against
        them. What is remembered at taxpayer level - their bank accounts, their
        chart of accounts, how their exports map - is what the *next* case reads,
        and a delete that took it would make tidying the list cost the work."""
        from sqlalchemy import text

        from app.db import SessionLocal

        await client.delete(f"/api/cases/{case_id}")

        async with SessionLocal() as session:
            assert await session.scalar(text("SELECT count(*) FROM taxpayers")) == 1

    async def test_deleting_it_twice_is_not_found(self, client, case_id):
        assert (await client.delete(f"/api/cases/{case_id}")).status_code == 204
        assert (await client.delete(f"/api/cases/{case_id}")).status_code == 404

    async def test_an_unknown_case_is_not_found(self, client):
        assert (await client.delete(f"/api/cases/{uuid.uuid4()}")).status_code == 404
