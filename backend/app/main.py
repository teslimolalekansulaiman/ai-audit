"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .investigation import regulatory
from .llm import LLMService
from .routers import assessments, cases, documents, investigation, llm, reference

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Embeds the regulatory corpus once, rather than per request."""
    if settings.load_demo_regulatory_corpus:
        try:
            chunks = await regulatory.load_demo_corpus(LLMService())
            logger.info("Regulatory corpus loaded: %s chunk(s).", chunks)
        except Exception:
            # A corpus that will not embed must not take the API down with it;
            # the regulatory tab reports the absence instead.
            logger.exception("Regulatory corpus could not be loaded; retrieval is unavailable.")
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
app.include_router(reference.router, prefix=settings.api_prefix)
app.include_router(documents.router, prefix=settings.api_prefix)
app.include_router(assessments.router, prefix=settings.api_prefix)
app.include_router(investigation.router, prefix=settings.api_prefix)
app.include_router(llm.router, prefix=settings.api_prefix)


@app.get("/health", tags=["meta"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
