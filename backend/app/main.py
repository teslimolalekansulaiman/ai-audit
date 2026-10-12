"""FastAPI application entry point."""

import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi import status as http_status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError

from . import model_profile
from .config import get_settings
from .routers import assessments, cases, checks, documents, investigation, llm, rag, reference, rules

settings = get_settings()
logger = logging.getLogger(__name__)


async def _schema_drift() -> str:
    """Whether the database is behind the code, said in one line. Empty if not.

    A deployment whose migrations have not run answers ordinary requests fine
    until something touches a column the new code knows about and the database
    does not - and then it is a 500 with a psycopg error underneath and nothing
    on the screen to connect the two. The report tab did exactly that when
    three penalty columns arrived: the code asked for them, the database had
    never heard of them, and every part of the trail said only "Request failed
    (500)".

    So it is checked once, at startup, where the answer is cheap and the log
    line is the first thing anybody reads. It reports and does not refuse:
    holding the whole service down over a pending migration would turn a broken
    screen into a broken deployment, and the drift is usually a step somebody
    has still to run rather than a reason to serve nothing.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from .db import engine

    here = Path(__file__).resolve().parent.parent
    heads = set(ScriptDirectory.from_config(Config(str(here / "alembic.ini"))).get_heads())

    async with engine.connect() as connection:
        # The table's absence is its own answer and not an error: alembic
        # creates it on the first upgrade, so a database without one has never
        # been migrated. Letting the query raise would report that through the
        # "could not check" path, which says the check failed rather than what
        # it found.
        present = await connection.scalar(text("SELECT to_regclass('alembic_version')"))
        if present is None:
            return (
                "The database has no alembic_version table, so no migration has ever been run "
                "against it. Run `alembic upgrade head`."
            )
        rows = await connection.execute(text("SELECT version_num FROM alembic_version"))
        applied = {row[0] for row in rows}

    if not applied:
        return "The database records no migration at all. Run `alembic upgrade head` against it."
    if applied == heads:
        return ""
    return (
        f"The database is at {', '.join(sorted(applied))} and this code expects "
        f"{', '.join(sorted(heads))}. Requests touching anything newer will fail with a "
        "database error. Run `alembic upgrade head` against it."
    )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Nothing to warm, and one thing to check.

    The regulatory corpus lives in the database, ingested through
    ``POST /api/regulations/ingest`` and persisted with its embeddings. It is
    not rebuilt at startup: an embedding pass over a real corpus is minutes of
    work, and doing it per process would make the API's readiness depend on a
    model being reachable.

    What is checked is whether the schema matches the code - see
    :func:`_schema_drift`.
    """
    try:
        drift = await _schema_drift()
    except Exception as cause:  # noqa: BLE001 - a check must not stop the app
        # Including "the database is unreachable", which is its own problem and
        # already visible on the first request. A startup check that can take
        # the service down is a worse failure than the one it reports.
        logger.warning("Could not check the database schema against the code: %s", cause)
    else:
        if drift:
            logger.error("SCHEMA OUT OF DATE. %s", drift)

    # Which models this instance answers on, read once rather than on the path
    # to every call. Failing here is not fatal for the same reason the check
    # above is not: an instance that could not read the choice serves the
    # models its own configuration names, which is a working deployment and
    # not a silent wrong one - the log says which it is.
    try:
        from .db import SessionLocal

        async with SessionLocal() as session:
            chosen = await model_profile.load(session, force=True)
    except Exception as cause:  # noqa: BLE001 - a read must not stop the app
        logger.warning("Could not read which models to answer on: %s", cause)
    else:
        logger.info("Answering on %s.", chosen or "the models this deployment configures")

    yield


app = FastAPI(
    title="AI E-Audit Platform API",
    version="0.1.0",
    description="Backend for ZATCA VAT desk audit case management.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cases.router, prefix=settings.api_prefix)
app.include_router(checks.router, prefix=settings.api_prefix)
app.include_router(reference.router, prefix=settings.api_prefix)
app.include_router(rules.router, prefix=settings.api_prefix)
app.include_router(documents.router, prefix=settings.api_prefix)
app.include_router(assessments.router, prefix=settings.api_prefix)
app.include_router(investigation.router, prefix=settings.api_prefix)
app.include_router(llm.router, prefix=settings.api_prefix)
app.include_router(rag.router, prefix=settings.api_prefix)


#: Postgres' own names for "the code asked for something this database has not
#: got", which is what a pending migration looks like from inside a query.
#:
#: Matched on the name rather than on the class, because psycopg raises these
#: through SQLAlchemy's wrapper and the wrapper is the same one an ordinary
#: constraint violation arrives in. A constraint violation is a bug in the
#: code; these four are a step somebody has still to run.
_PENDING_MIGRATION = frozenset(
    {
        "UndefinedColumn",
        "UndefinedTable",
        "UndefinedObject",
        # An enum value the code knows and the type does not. The columns are
        # the usual shape of this; a new member of an existing enum is the one
        # that reaches a query as a bad cast instead.
        "InvalidTextRepresentation",
    }
)


@app.exception_handler(DBAPIError)
async def _database_error(_: Request, cause: DBAPIError) -> JSONResponse:
    """A query the database could not answer, and whether that is anybody's bug.

    :func:`_schema_drift` has said this at startup for a while, and saying it
    there was not enough. The log line is read by whoever is looking at the
    logs; what reached the auditor was still "Something went wrong. Request
    failed (500)." on the one screen they needed, which is the same thing a
    real bug looks like and the exact failure that function was written about.

    So the answer is given where the question was asked. A database error that
    names something the schema has not got is checked against the migrations
    once, there and then - a query, on a path that is already failing - and
    where the database really is behind, the response says so and says what to
    run. Re-checked rather than remembered from startup, because the useful
    case is somebody running the migration while the service is up, and a
    remembered answer would go on blaming a migration that has since been run.

    Everything else is reported as it was. A constraint violation, a deadlock
    or a bad cast in code the schema supports perfectly is a bug, and dressing
    it as a pending migration would send whoever reads it to the one place the
    problem is not.
    """
    kind = type(getattr(cause, "orig", cause)).__name__
    if kind in _PENDING_MIGRATION:
        try:
            drift = await _schema_drift()
        except Exception:  # noqa: BLE001 - already on a failing path
            drift = ""
        if drift:
            logger.error("SCHEMA OUT OF DATE. %s", drift)
            return JSONResponse(
                status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"detail": f"The database is behind this build. {drift}"},
            )
    # Named and placed, the way an unhandled exception already is. This said
    # "The database could not answer that request." and nothing else: true of a
    # constraint violation, a deadlock, a bad cast and a serialisation failure
    # alike, and enough to tell them apart in none of them. An auditor who hits
    # one mid-round has a screenshot and no way to turn it into a defect, and
    # whoever reads the log has no reference to find the trace by - which is
    # exactly the lesson the handler below this one was written for, applied to
    # every failure except the ones the database raises.
    #
    # The driver's name for the fault and the innermost line in this repository
    # that led there. Never the exception's own message: a database error
    # quotes the row it failed on, and a supplier's name or a figure has no
    # business on a page that may be shared.
    ref = uuid.uuid4().hex[:8]
    logger.exception("Database error %s [ref %s] at %s", kind, ref, _where(cause))
    return JSONResponse(
        status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": (
                f"The database could not answer that request: {kind} at {_where(cause)} "
                f"(ref {ref}). The server log holds the trace under that reference."
            )
        },
    )


@app.exception_handler(Exception)
async def _unhandled(_: Request, cause: Exception) -> JSONResponse:
    """A defect, named on the screen rather than only in the log.

    FastAPI answers an unhandled exception with the two words "Internal Server
    Error", as plain text. The client cannot read a detail out of that, so it
    falls back to its own wording, and what the auditor sees is "Request failed
    (500)." - a sentence that is true of every failure this platform has and
    distinguishes none of them.

    It cost a day. A screen reporting that could have been a pending migration,
    a case that does not exist, or a bug in one route out of six, and the only
    way to tell was to go and read the server log - which the person looking at
    the screen generally cannot do. The drift handler above already learned
    this lesson for one kind of failure; this is the rest of them.

    The type and the place, and nothing else. A traceback on a screen is an
    invitation, and the exception *message* can carry a row's contents - a
    supplier's name, a figure, a parsed cell quoted back - which has no business
    on a page that may be shared or screenshotted. So the message is dropped and
    the innermost frame is kept: a file and a line number are a property of this
    repository, identical for every taxpayer, and they are what turns a
    screenshot into a defect somebody can open.

    "AttributeError" alone is most of a day. It says a defect exists and leaves
    the search to whoever can read the log, which is not the person looking at
    the screen - and on a path only a loaded corpus or a reachable model
    exercises, it is not reproducible from the suite either.
    """
    ref = uuid.uuid4().hex[:8]
    logger.exception("Unhandled %s [ref %s] at %s", type(cause).__name__, ref, _where(cause))
    return JSONResponse(
        status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": (
                f"Something in this request failed: {type(cause).__name__} at {_where(cause)} "
                f"(ref {ref}). This is a defect rather than anything about the case; the server "
                "log holds the trace under that reference."
            )
        },
    )


def _where(cause: BaseException) -> str:
    """The innermost frame inside this application, as ``file:line``.

    Innermost *ours*, not innermost: a failure raised two frames down in a
    driver reports the driver, and the line worth opening is the last one in
    this repository that led there. Falls back to the true innermost frame
    where nothing in the chain is ours, which is itself worth seeing.

    Carries no values. A frame is a path and a number - the same for every
    taxpayer this platform will ever run against - which is what makes it safe
    to print on a screen that may be shared.
    """
    import traceback

    frames = traceback.extract_tb(cause.__traceback__)
    if not frames:
        return "an unknown line"
    ours = [frame for frame in frames if f"{os.sep}app{os.sep}" in frame.filename]
    frame = (ours or frames)[-1]
    # Relative to the package, so the line reads as something to open rather
    # than as a path on whichever machine happened to serve the request.
    name = frame.filename
    marker = f"{os.sep}app{os.sep}"
    if marker in name:
        name = "app" + os.sep + name.split(marker, 1)[1]
    return f"{name}:{frame.lineno}"


@app.get("/health", tags=["meta"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


# The built frontend, where one is present in the image.
#
# Mounted last, so every route above wins: the API keeps /api, the docs keep
# theirs, and this answers whatever is left - which is the single-page app and
# its assets.
#
# Serving both halves from one process is not a tidiness preference. Two Cloud
# Run services means the first must authenticate to the second, and nginx has
# no identity to present: where an organisation forbids allUsers, the backend
# cannot be made to accept an anonymous hop, and the proxy answers 401 on every
# /api call while the app itself loads. One service has no hop to authenticate.
#
# Absent in local development, where Vite serves the frontend and proxies /api
# here, so the mount is conditional rather than assumed.
_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if _STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="frontend")
    logger.info("Serving the built frontend from %s", _STATIC_DIR)
