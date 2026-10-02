"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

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
