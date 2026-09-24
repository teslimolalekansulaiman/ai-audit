"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .routers import assessments, cases, checks, documents, investigation, llm, rag, reference

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Nothing to warm.

    The regulatory corpus lives in the database, ingested through
    ``POST /api/regulations/ingest`` and persisted with its embeddings. It is
    not rebuilt at startup: an embedding pass over a real corpus is minutes of
    work, and doing it per process would make the API's readiness depend on a
    model being reachable.
    """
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
