"""Test fixtures.

Integration tests run against a real PostgreSQL database, because the schema
relies on Postgres-specific features (native enums, regex CHECK constraints).
Point TEST_DATABASE_URL at a throwaway database before running them.
"""

import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://audit@127.0.0.1:55432/audit_test"
)
# Must be set before app modules import, since the engine is built at import time.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# The offline adapter keeps the API tests credential-free.
os.environ.setdefault("LLM_TARGET", "echo")
os.environ.setdefault("LLM_DEFAULT_MODEL", "offline-test-model")
os.environ.setdefault("LLM_CAPABILITIES", "json_output,document_understanding,temperature")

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

_ADMIN_DSN = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")


def _ensure_database() -> None:
    """Creates the test database if it is not there yet."""
    target = _ADMIN_DSN.rsplit("/", 1)[-1]
    admin = _ADMIN_DSN.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{target}"')


@pytest.fixture(scope="session")
def database() -> None:
    _ensure_database()
    engine = create_engine(TEST_DATABASE_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture
def clean_tables(database) -> None:
    """Each test starts from an empty database.

    Every mapped table, not a hand-kept list: the investigation schema grows,
    and a table missed here leaks rows into the next test.
    """
    engine = create_engine(TEST_DATABASE_URL)
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    engine.dispose()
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
            "officer": "Sara Al-Juhani",
        },
    }
