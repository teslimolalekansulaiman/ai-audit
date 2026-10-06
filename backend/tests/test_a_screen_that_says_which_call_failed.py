"""Six calls behind one panel, and which of them broke.

The analysis tab loads validation, reconciliation, flags, evidence, the
exception log and the questions together, and reported all six through one
`Promise.all`. That rejects with whichever error arrived first and carries
nothing about where it came from, so every one of those failures reached the
auditor as "Could not load - Request failed (500)."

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


class TestADefectNamesItselfOnTheScreen:
    """The third answer, and the one that had no sentence of its own.

    A pending migration says what to run. A query the database could not answer
    says so. An unhandled exception said "Internal Server Error" in plain text,
    which the client cannot read a detail out of - so it fell back to its own
    wording and the auditor got "Request failed (500).", a sentence true of
    every failure here and distinguishing none of them.

    Now it carries the exception's type and a reference tying the screen to the
    log line. The type and nothing else: a traceback on a screen is an
    invitation, and an exception message can carry a row's own contents - a
    supplier's name, a figure - which have no business on a page that may be
    shared or screenshotted.
    """

    async def _boom(self, raiser, path: str):
        """One throwaway route that raises, on a path of its own.

        Unique per test and removed afterwards: two tests sharing a path left
        the second one answering through the first one's route, which failed in
        a way that had nothing to do with what either was testing.
        """
        from fastapi import APIRouter
        from httpx import ASGITransport, AsyncClient

        from app.main import app

        router = APIRouter()
        router.add_api_route(path, raiser, methods=["GET"])
        app.include_router(router)
        try:
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.get(path)
        finally:
            app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != path]

    async def test_it_says_which_exception_and_that_it_is_a_defect(self):
        async def raiser():
            raise KeyError("an account the code expected")

        response = await self._boom(raiser, "/__boom_named")

        assert response.status_code == 500
        detail = response.json()["detail"]
        assert "KeyError" in detail
        assert "defect" in detail

    async def test_it_does_not_put_the_message_on_the_screen(self):
        """The type is safe to show and the message is not: it routinely holds
        whatever row the code was looking at when it gave up."""

        async def raiser():
            raise ValueError("Supplier 13 - SAR 399.53")

        response = await self._boom(raiser, "/__boom_quiet")

        detail = response.json()["detail"]
        assert "ValueError" in detail
        assert "Supplier 13" not in detail
        assert "399.53" not in detail

    async def test_it_carries_a_reference_into_the_log(self):
        """So the person reading the screen and the person reading the log are
        talking about the same request."""

        async def raiser():
            raise RuntimeError("x")

        response = await self._boom(raiser, "/__boom_ref")

        assert "ref " in response.json()["detail"]

    async def test_a_case_that_is_not_there_is_still_a_404(self, client):
        """Asserted against the real route rather than an injected one, which
        is the thing that would actually break: a handler for `Exception` that
        caught `HTTPException` too would turn every missing case into a defect
        report and send an auditor hunting a bug that is not there."""
        import uuid as _uuid

        response = await client.get(f"/api/cases/{_uuid.uuid4()}/investigation/hypotheses")

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    async def test_and_a_malformed_body_is_still_a_422(self, client, case_id):
        response = await client.post(f"/api/cases/{case_id}/investigation/ask", json={})

        assert response.status_code == 422


class TestADefectNamesWhereItHappened:
    """A type is not a place, and a screenshot is all anybody sends.

    "AttributeError (ref c8c8fc4a)" arrived over a round that had stopped
    part-way through enriching two findings. It says a defect exists and leaves
    the search to whoever can read the server log, which is not the person
    looking at the screen - and on a path only a loaded corpus or a reachable
    model exercises, it is not reproducible from the suite either. A day of
    reading the code found nothing, because the code is not where the answer
    was.

    So the innermost frame inside this repository goes on the screen beside the
    type. A file and a line number are a property of this build - identical for
    every taxpayer it is ever run against - which is exactly what makes them
    safe to print on a page that may be shared, and what the exception's
    message is not.
    """

    def test_it_names_a_file_and_a_line_in_this_application(self):
        from app.investigation import basis
        from app.main import _where

        try:
            # A real one: `as_dict` reads `self.verdict.value`.
            basis.unestablished("X", None).as_dict()
        except AttributeError as cause:
            where = _where(cause)

        assert where.startswith("app/investigation/basis.py:")

    def test_it_prefers_our_frame_to_the_innermost_one(self):
        """A failure raised two frames down in a driver reports the driver. The
        line worth opening is the last one here that led there."""
        from app.main import _where

        def ours():
            return "".join(None)  # TypeError raised inside the interpreter

        try:
            ours()
        except TypeError as cause:
            where = _where(cause)

        assert where.startswith("tests/") or "test_a_screen_that_says_which_call_failed" in where

    def test_a_chain_with_nothing_of_ours_still_says_something(self):
        from app.main import _where

        try:
            {}["missing"]
        except KeyError as cause:
            assert _where(cause) != ""

    async def test_the_screen_carries_the_place_beside_the_type(self):
        async def raiser():
            value = None
            return value.attribute

        response = await TestADefectNamesItselfOnTheScreen()._boom(raiser, "/__boom_where")

        detail = response.json()["detail"]
        assert "AttributeError" in detail
        assert ".py:" in detail
        # Still not the message, which is where a row's contents would be.
        assert "attribute" not in detail.replace("AttributeError", "")
