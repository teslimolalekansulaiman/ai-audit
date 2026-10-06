"""A deployment whose migrations have not run says so, once, at startup.

This exists because of how it failed. Three penalty columns were added to the
report, the code was deployed, and the migration was not run - so every query
SQLAlchemy built for that table named columns the database had never heard of.
What reached the auditor was "Something went wrong. Request failed (500)." on
the one screen they needed, and nothing anywhere connected that to a pending
migration. The code was right, the data was right, and the only thing wrong was
a step somebody had still to run.

A 500 is the worst possible way to report that, because it is the same thing a
real bug looks like. So the schema is compared to the code once, at startup,
where the answer costs one query and the line is the first thing anybody reads
in the log.

It reports and does not refuse. Holding the service down over a pending
migration turns a broken screen into a broken deployment, and most of the API
keeps working while the drift is on one table.
"""

import pathlib

import pytest
from sqlalchemy import text

from app.db import engine
from app.main import _schema_drift

pytestmark = pytest.mark.anyio


async def _stamp(version: str | None) -> list[str]:
    """Sets alembic_version to one row, or none, and returns what was there.

    The table is created if it is missing, because the suite's database is
    built from ``Base.metadata`` rather than by migrating - which is itself a
    state the check has to answer for, and is tested separately below.
    """
    async with engine.begin() as connection:
        await connection.execute(
            text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        rows = await connection.execute(text("SELECT version_num FROM alembic_version"))
        before = [row[0] for row in rows]
        await connection.execute(text("DELETE FROM alembic_version"))
        if version is not None:
            await connection.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": version}
            )
    return before


async def _restore(versions: list[str]) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("DELETE FROM alembic_version"))
        for version in versions:
            await connection.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": version}
            )


class TestWhatItReports:
    async def test_a_database_at_head_says_nothing(self, clean_tables):
        """Silence is the whole point on a healthy deployment. A line every
        startup is a line nobody reads by the third one."""
        from pathlib import Path

        from alembic.config import Config
        from alembic.script import ScriptDirectory

        import app

        here = Path(app.__file__).resolve().parent.parent
        head = ScriptDirectory.from_config(Config(str(here / "alembic.ini"))).get_current_head()

        before = await _stamp(head)
        try:
            assert await _schema_drift() == ""
        finally:
            await _restore(before)

    async def test_a_database_behind_names_both_revisions_and_the_command(self, clean_tables):
        """Both, because "out of date" alone leaves somebody reading migration
        files to work out how far. And the command, because the next thing they
        need is not a diagnosis, it is the line to run."""
        before = await _stamp("d5a81f3c60b7")
        try:
            drift = await _schema_drift()
        finally:
            await _restore(before)

        assert "d5a81f3c60b7" in drift
        assert "alembic upgrade head" in drift
        assert "this code expects" in drift

    async def test_a_database_with_no_migration_recorded_is_its_own_message(self, clean_tables):
        """An empty table is not "behind by some revisions" - there is no
        revision to name, and reporting one would be inventing it."""
        before = await _stamp(None)
        try:
            drift = await _schema_drift()
        finally:
            await _restore(before)

        assert "records no migration at all" in drift
        assert "alembic upgrade head" in drift

    async def test_a_database_that_was_never_migrated_is_answered_not_raised(self, clean_tables):
        """The suite's own database is this: built from the metadata, with no
        alembic_version table anywhere. Letting the query raise would report it
        as "the check failed" rather than as what it found."""
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS alembic_version"))

        drift = await _schema_drift()
        assert "no alembic_version table" in drift
        assert "alembic upgrade head" in drift


class TestWhatItWillNotDo:
    async def test_it_does_not_stop_the_application(self, clean_tables):
        """The check reports; the app serves. A startup gate on a pending
        migration would take the whole service down over one stale table, which
        is a worse failure than the one it is reporting."""
        import inspect

        from app.main import lifespan

        source = inspect.getsource(lifespan)
        assert "raise" not in source
        assert "sys.exit" not in source

    async def test_and_a_check_that_cannot_run_is_not_fatal_either(self, clean_tables):
        """An unreachable database is its own problem, already visible on the
        first request. A diagnostic that can take the service down is not a
        diagnostic."""
        import inspect

        from app.main import lifespan

        source = inspect.getsource(lifespan)
        assert "except Exception" in source
        assert "logger.warning" in source


class TestItAlsoSaysItWhereTheQuestionWasAsked:
    """Saying it at startup was not enough, and the way it was not is the whole
    reason this module exists.

    The log line is read by whoever is reading the logs. What reached the
    auditor was still "The investigation stopped. Request failed (500)." on the
    screen they were working - which is the same thing a real bug looks like,
    and is the exact failure the startup check was written about. It had the
    sentence and no way to put it in front of anyone.

    So a database error naming something the schema has not got is checked
    against the migrations there and then, and where the database really is
    behind, that is what comes back.
    """

    async def _handled(self, error):
        from app.main import _database_error

        return await _database_error(None, error)

    def _undefined_column(self):
        from psycopg.errors import UndefinedColumn
        from sqlalchemy.exc import ProgrammingError

        return ProgrammingError(
            "SELECT datasets.statement_holder FROM datasets",
            {},
            UndefinedColumn("column datasets.statement_holder does not exist"),
        )

    async def test_a_query_for_a_column_the_schema_has_not_got_names_the_migration(self):
        import json

        before = await _stamp("0000deadbeef")
        try:
            got = await self._handled(self._undefined_column())
        finally:
            await _restore(before)

        assert got.status_code == 503
        detail = json.loads(got.body.decode())["detail"]
        assert "behind this build" in detail
        assert "alembic upgrade head" in detail

    async def test_and_the_same_error_on_a_schema_that_is_current_is_still_a_bug(self):
        """Reported as what it is. A query that names a missing column against a
        database at the right revision is the code asking for something nothing
        ever created, and sending whoever reads it to run a migration would send
        them to the one place the problem is not."""
        import json

        from alembic.config import Config
        from alembic.script import ScriptDirectory

        here = pathlib.Path(__file__).resolve().parents[1]
        head = ScriptDirectory.from_config(Config(str(here / "alembic.ini"))).get_heads()[0]

        before = await _stamp(head)
        try:
            got = await self._handled(self._undefined_column())
        finally:
            await _restore(before)

        assert got.status_code == 500
        assert "migration" not in json.loads(got.body.decode())["detail"].lower()

    async def test_a_constraint_violation_is_never_blamed_on_a_migration(self):
        """A deadlock, a unique violation or a bad cast in code the schema
        supports perfectly arrives in the same wrapper. Only the four errors
        that mean "this database has not got that" are looked at."""
        import json

        from psycopg.errors import UniqueViolation
        from sqlalchemy.exc import IntegrityError

        before = await _stamp("0000deadbeef")
        try:
            got = await self._handled(IntegrityError("INSERT ...", {}, UniqueViolation("duplicate key")))
        finally:
            await _restore(before)

        assert got.status_code == 500
        assert "alembic" not in json.loads(got.body.decode())["detail"].lower()

    async def test_it_is_asked_again_rather_than_remembered(self):
        """The useful case is somebody running the migration while the service
        is up. An answer cached at startup would go on blaming a migration that
        has since been run, which is the same unhelpfulness pointed the other
        way."""
        import inspect

        from app.main import _database_error

        source = inspect.getsource(_database_error)
        assert "await _schema_drift()" in source


class TestADatabaseErrorIsAsOpenableAsAnyOther:
    """What the screen gave an auditor who hit one mid-round.

    "The database could not answer that request." - true of a constraint
    violation, a deadlock, a bad cast and a serialisation failure alike, and
    enough to tell them apart in none of them. They had a screenshot, no way to
    turn it into a defect, and nothing to correlate with the log; whoever read
    the log had no reference to find the trace by.

    Which is the lesson the unhandled handler beside this one was written for,
    applied to every failure except the ones the database raises. So a database
    error now names the driver's fault, the innermost line in this repository
    that led there, and a reference the log carries too.
    """

    async def _handled(self, cause):
        from app.main import _database_error

        return await _database_error(None, cause)

    def _violation(self):
        from psycopg.errors import UniqueViolation
        from sqlalchemy.exc import IntegrityError

        try:
            raise IntegrityError("INSERT ...", {}, UniqueViolation("duplicate key"))
        except Exception as raised:  # noqa: BLE001 - a traceback is the subject
            return raised

    async def test_it_names_the_fault_the_driver_reported(self):
        import json

        got = await self._handled(self._violation())

        assert "UniqueViolation" in json.loads(got.body.decode())["detail"]

    async def test_it_names_a_file_and_a_line(self):
        """Raised from this test, so the frame reported is this one - `_where`
        falls back to the true innermost frame where nothing in the chain is
        ours, which is itself worth seeing. What is tested is that a place is
        named at all, which is what the message used to lack entirely."""
        import json
        import re

        got = await self._handled(self._violation())

        assert re.search(r"\.py:\d+", json.loads(got.body.decode())["detail"])

    async def test_it_carries_a_reference_the_log_can_be_searched_by(self):
        import json
        import re

        got = await self._handled(self._violation())

        assert re.search(r"\(ref [0-9a-f]{8}\)", json.loads(got.body.decode())["detail"])

    async def test_it_does_not_print_what_the_row_said(self):
        """A database error quotes the row it failed on, and a supplier's name
        or a figure has no business on a page that may be screenshotted."""
        import json

        got = await self._handled(self._violation())

        assert "duplicate key" not in json.loads(got.body.decode())["detail"]

    async def test_a_database_behind_the_build_still_says_that_instead(self):
        """The one case with a better answer than a line number keeps it."""
        import json

        before = await _stamp("0000deadbeef")
        try:
            got = await self._handled(self._undefined())
        finally:
            await _restore(before)

        assert "behind this build" in json.loads(got.body.decode())["detail"]

    def _undefined(self):
        from psycopg.errors import UndefinedColumn
        from sqlalchemy.exc import ProgrammingError

        try:
            raise ProgrammingError("SELECT ...", {}, UndefinedColumn("no such column"))
        except Exception as raised:  # noqa: BLE001 - a traceback is the subject
            return raised
