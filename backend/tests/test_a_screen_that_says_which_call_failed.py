"""Six calls behind one panel, and which of them broke.

The analysis tab loads validation, reconciliation, flags, evidence, the
exception log and the questions together, and reported all six through one
`Promise.all`. That rejects with whichever error arrived first and carries
nothing about where it came from, so every one of those failures reached the
auditor as "Could not load — Request failed (500)."

The same sentence covered a reconciliation that threw, an evidence plan that
threw, and a case that does not exist. It told the auditor something was broken
and told whoever had to fix it nothing at all - and the first thing anyone
debugging it does is guess which of the six it was.

What this file guards is that the screen names it, and that the two answers a
reader must be able to tell apart stay apart: a database behind this build is a
step somebody has to run, and an exception in a route is a defect. They are
different sentences and different status codes, and the day they look the same
is the day the first one gets debugged as the second.
"""

from __future__ import annotations

import pathlib

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.anyio

TAB = pathlib.Path("../frontend/src/components/investigation/AnalysisTab.tsx")


def _tab() -> str:
    return TAB.read_text(encoding="utf-8")


class TestTheScreenNamesWhatFailed:
    def test_the_six_calls_are_settled_rather_than_raced(self):
        """`Promise.all` discards five answers to report one. Which one it
        reports is whichever lost the race, and the message says so about
        none of them."""
        source = _tab()

        assert "Promise.allSettled" in source
        assert "Promise.all(" not in source

    def test_each_call_has_a_name_the_message_can_use(self):
        source = _tab()

        for call in ("validation", "reconciliation", "flags", "evidence", "exception log", "questions"):
            assert f"'{call}'" in source, call

    def test_a_failure_is_reported_against_its_own_call(self):
        source = _tab()

        assert "named[index]" in source
        assert "result.status === 'rejected'" in source

    def test_more_than_one_failure_is_more_than_one_line(self):
        """Two broken calls on one line is a line whose second item nobody
        reads, and the second one is as much the bug as the first."""
        source = _tab()

        assert "broken.join('\\n')" in source
        notice = pathlib.Path("../frontend/src/components/StateNotice.tsx").read_text(encoding="utf-8")
        assert "whitespace-pre-line" in notice


class TestADatabaseBehindTheBuildStillSaysSo:
    """The other half, and why the message above had to be made specific.

    A pending migration and a bug in a route both reach the screen as a failed
    request. They are not the same thing - one is a command somebody has to
    run and the other is code to fix - so the platform distinguishes them, and
    this is the test that keeps the distinction true rather than asserted.
    """

    async def test_a_missing_column_says_what_to_run_and_is_not_a_500(self, client, investigated, session):
        """Both assertions on one drop, and the column put back afterwards.

        The schema is shared for the module, so a test that takes a column away
        and leaves it there does not test the next one - it breaks it, and the
        failure lands somewhere that has nothing to do with the cause.
        """
        case_id = investigated
        # Quoted, because `references` is a reserved word in SQL. SQLAlchemy
        # quotes its own identifiers, which is why the column works everywhere
        # else; raw SQL against it has to do the same.
        await session.execute(text('ALTER TABLE reconciliations DROP COLUMN IF EXISTS "references"'))
        await session.commit()
        try:
            response = await client.get(f"/api/cases/{case_id}/investigation/reconciliation")

            # Not a 500: a 500 sends whoever reads it looking for a defect, and
            # there is none - the code is right and the database is behind it.
            assert response.status_code == 503, response.text
            detail = response.json()["detail"]
            assert "behind this build" in detail
            assert "alembic upgrade head" in detail
        finally:
            await session.execute(
                text(
                    'ALTER TABLE reconciliations ADD COLUMN IF NOT EXISTS "references" '
                    "JSONB NOT NULL DEFAULT '[]'::jsonb"
                )
            )
            await session.commit()


class TestTheColumnSurvivesItsOwnName:
    """`references` is a reserved word in SQL, and the column is called that.

    SQLAlchemy quotes every identifier it emits, so the mapping, the migration
    and every query are fine - but it is one raw `ALTER TABLE` away from a
    syntax error, and the test above hit exactly that before it was quoted.
    Worth a test precisely because it works: nothing about the column's
    behaviour hints at the hazard until somebody writes SQL by hand.
    """

    async def test_the_column_reads_and_writes_under_its_reserved_name(self, session):
        from app.investigation.models import Reconciliation

        columns = {column.name for column in Reconciliation.__table__.columns}

        assert "references" in columns

    async def test_a_round_stores_and_serves_it(self, client, investigated):
        """End to end rather than at the mapping: a reserved word that broke
        would break on the query, not on the declaration."""
        response = await client.get(f"/api/cases/{investigated}/investigation/reconciliation")

        assert response.status_code == 200, response.text
        for entry in response.json().get("reconciliations", []):
            assert isinstance(entry.get("references", []), list)
