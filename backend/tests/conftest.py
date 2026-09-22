"""Test fixtures.

Integration tests run against a real PostgreSQL database, because the schema
relies on Postgres-specific features (native enums, regex CHECK constraints).
Point TEST_DATABASE_URL at a throwaway database before running them.
"""

import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://audit@127.0.0.1:55432/audit_test"
)

#: One database per xdist worker, and the suite does not work without it.
#:
#: Every test starts by emptying the tables it is about to use. Under `-n 4`
#: that is four processes emptying the same tables while the other three are
#: mid-test, so rows vanish underneath assertions and the failures move around
#: between runs - which reads as flakiness and is not. Separate databases make
#: the isolation the fixtures already assume actually true.
#:
#: Appended here rather than in the fixture because DATABASE_URL is read below
#: at import time: app modules build their engine when they are imported, and a
#: worker that decided its database later would already have connected to the
#: wrong one. PYTEST_XDIST_WORKER is set by the plugin in each worker's
#: environment before any of this runs, and is absent in a single-process run,
#: which then uses the database it always did.
_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")
if _WORKER:
    TEST_DATABASE_URL = f"{TEST_DATABASE_URL}_{_WORKER}"

# Must be set before app modules import, since the engine is built at import time.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# The offline adapter keeps the API tests credential-free.
os.environ.setdefault("LLM_TARGET", "echo")
os.environ.setdefault("LLM_DEFAULT_MODEL", "offline-test-model")
os.environ.setdefault("LLM_CAPABILITIES", "json_output,document_understanding,temperature")
# No proxy authenticates anyone in a test run, so the suite names its own actor
# the way a development machine does. Tests that care about the identity rule
# itself override this - see tests/test_identity.py.
os.environ.setdefault("DEV_ACTOR", "test@example.invalid")

# The settings read a .env beside the compose file so an operator can point the
# platform at a real model. A developer who has done that would otherwise find
# their own configuration inside these tests - an EMBEDDING_TARGET set for the
# running stack silently changing what a unit test of the settings observes.
# The suite reads the environment above and nothing else.
from app.llm.config import LLMSettings  # noqa: E402

LLMSettings.model_config["env_file"] = None

import psycopg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import Base  # noqa: E402
from app.investigation import models as investigation_models  # noqa: E402,F401
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402,F401
    AuditCase,
    CaseAssessment,
    CaseDocument,
    CaseStatusEvent,
    LLMTraceRecord,
    Taxpayer,
    TaxpayerActivity,
)
from app.rag import models as rag_models  # noqa: E402,F401

_ADMIN_DSN = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")


def _ensure_database() -> None:
    """Creates the test database if it is not there yet."""
    target = _ADMIN_DSN.rsplit("/", 1)[-1]
    admin = _ADMIN_DSN.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{target}"')


#: Postgres extensions the schema depends on. pgvector holds the embeddings;
#: pg_trgm backs the fuzzy article-title match that finds a provision when the
#: question uses the singular and the heading uses a broken plural.
_EXTENSIONS = ("vector", "pg_trgm")


def _ensure_extensions() -> None:
    with psycopg.connect(_ADMIN_DSN, autocommit=True) as conn:
        for extension in _EXTENSIONS:
            conn.execute(f"CREATE EXTENSION IF NOT EXISTS {extension}")


@pytest.fixture(scope="session")
def database() -> None:
    _ensure_database()
    _ensure_extensions()
    engine = create_engine(TEST_DATABASE_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


#: Asks every mapped table whether it holds anything, in one statement.
#:
#: Built once. ``EXISTS`` stops at the first row, so each arm is a lookup
#: rather than a count, and the whole probe is about a millisecond over sixty
#: tables. Exact, and deliberately not ``pg_stat_user_tables.n_live_tup``: that
#: is an estimate maintained by the stats collector, and a table it reports
#: empty while holding rows leaks them into the next test - a silent isolation
#: failure, which is worse than the seconds it would save.
_OCCUPIED = " UNION ALL ".join(
    f"SELECT '{table.name}' WHERE EXISTS (SELECT 1 FROM \"{table.name}\")"
    for table in Base.metadata.sorted_tables
)


@pytest.fixture(scope="session")
def _reset_engine(database):
    """One engine for the whole run, rather than one per test.

    Building and disposing an engine around a single statement pays for a
    connection every time; at several thousand tests that is a minute of the
    run spent on handshakes.
    """
    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def clean_tables(_reset_engine) -> None:
    """Each test starts from an empty database.

    Every mapped table, not a hand-kept list: the investigation schema grows,
    and a table missed here leaks rows into the next test.

    Only the tables that hold something are truncated, because TRUNCATE takes
    an ACCESS EXCLUSIVE lock on every table named whether or not it has rows -
    and naming all sixty cost 189 ms per test, which over the suite is about
    eleven minutes spent emptying tables that were already empty. Most tests
    leave one or two dirty. Measured: 189 ms to 1.5 ms where nothing was
    written, 10 ms where something was.
    """
    with _reset_engine.begin() as conn:
        dirty = [row[0] for row in conn.execute(text(_OCCUPIED))]
        if dirty:
            names = ", ".join(f'"{name}"' for name in dirty)
            conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
async def client(clean_tables) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def case_payload() -> dict:
    """A valid create-case request body."""
    return {
        "taxpayer": {
            "name": "Qassim Dairy Products Co.",
            "contact_phone": "+966512345678",
            "contact_address": "Industrial Area 2, Buraydah 52371",
            "activity_codes": ["10", "46"],
            "tin": "3087654321",
            "vat_number": "308765432100103",
            "email": "tax@qassimdairy.com.sa",
            "size": "MEDIUM",
        },
        "audited_before": True,
        "previous_findings": "2023 audit: input VAT on blocked expenses disallowed; settled in full.",
        "creation_reason": "Risk-based selection: refund claims across three consecutive periods.",
        "tax_period_from": "2025-01-01",
        "tax_period_to": "2025-12-31",
        "team": {
            "manager": "Faisal Al-Harbi",
            "supervisor": "Reem Al-Ghamdi",
            # A medium taxpayer, so an officer who works that segment. The
            # roster segregates small/medium from large and the API refuses a
            # crossing, which this fixture used to make without noticing.
            "officer": "Mohammed Al-Balawi",
        },
    }


# --------------------------------------------------------- the demo pack
# Three test modules each built their own copy of these, which is three places
# to change when the upload contract moves and three chances to have them drift
# apart. They live here now; a module needing a different arrangement can still
# define its own, since a local fixture wins over one in conftest.
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(scope="session")
def pack():
    """The generated audit pack: a return and two registers, with planted faults."""
    from app.demo.pack import generate_pack

    return generate_pack()


@pytest.fixture
async def session(clean_tables):
    """A database session for testing a service directly.

    Service-layer behaviour is worth testing without a request in the way: a
    planner or a consolidator is a function of the data, and routing every such
    test through HTTP tests the router twice and the logic once.
    """
    from app.db import SessionLocal

    async with SessionLocal() as handle:
        yield handle
        await handle.rollback()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def attach(client, case_id: str, kind: str, name: str, data) -> None:
    """Uploads one workbook against a document type the caller has decided."""
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"]


@pytest.fixture
async def investigated(client, case_id, pack) -> str:
    """A case with the pack attached and one round run against it.

    Deliberately not sign-off-cleared: the pack carries faults, the rulebook
    raises Criticals against them, and a test that needs the gate open should
    say so itself rather than inherit it silently.
    """
    await attach(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    response = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})
    assert response.status_code == 201, response.text
    return case_id


#: Fixtures that mean a test reaches the database.
#:
#: Every one of them ends at ``clean_tables``, which truncates and is the
#: expensive part; naming the ones above it as well makes the intent legible
#: without having to trace the chain each time. pytest resolves the chain
#: anyway - ``fixturenames`` holds what a test asks for *and* what those ask
#: for - so a new fixture built on any of these is caught without being listed.
_DATABASE_FIXTURES = frozenset(
    {"database", "clean_tables", "_reset_engine", "session", "client", "case_id", "investigated"}
)


def pytest_collection_modifyitems(items):
    """Marks the integration tests, from what they ask for rather than by hand.

    The suite is two suites wearing one name. Around half the files touch a
    real database - they upload workbooks, run rounds, and read back what was
    stored - and they are most of the wall clock. The rest are arithmetic,
    parsing and rule logic, and they finish in seconds.

    Running them together means a change to a VAT calculation waits behind an
    end-to-end round, which is how a suite stops being something anybody runs
    while they work. Separated, ``pytest -m "not db"`` is the loop and the full
    run is what happens before a push.

    Derived rather than declared, and that is the whole point. A marker written
    on a test by hand is correct until somebody adds a fixture to it, at which
    point the test quietly runs against a database in a suite that claims not
    to - or worse, is dropped from the fast run while still appearing to be in
    it. Asking what the test actually requests cannot drift from what it does.

    Nothing is excluded by default. The full suite is still the full suite; the
    marker only makes the split selectable.
    """
    for item in items:
        if _DATABASE_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.db)
