"""Regulatory retrieval for audit flags.

The workspace's link into :mod:`app.rag`. A flag carries the regulatory
concepts it is about; this turns those into a retrieval against the ingested
corpus, restricted to the versions that governed the case's own audit period,
and returns passages in the shape the citation table stores.

Three things it will not do, and each of them is a way a citation could stop
being checkable:

* It does not retrieve when no corpus is loaded. The tab says so, and a flag is
  reported with no regulatory basis rather than one recalled from a model.
* It does not compose a reference. The reference and the citation identifier
  both come from the retrieval layer, which minted them at ingestion from the
  document's own structure.
* It does not decide applicability. Everything it returns is *potentially
  applicable*: retrieval establishes that a provision matched the concepts a
  flag is about, and nothing more. Whether its conditions are met is the
  assessment's judgement, on different evidence.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from ..llm import LLMService
from ..rag import indexing, retrieval
from .enums import Applicability


async def corpus_status(session: AsyncSession) -> dict:
    """What is loaded, for the tab header and the readiness endpoint."""
    summary = await indexing.corpus_summary(session)
    summary["loaded"] = bool(summary.get("retrievable_chunks"))
    return summary


async def corpus_loaded(session: AsyncSession) -> bool:
    return bool((await indexing.corpus_summary(session)).get("retrievable_chunks"))


async def corpus_name(session: AsyncSession) -> str | None:
    """The instruments loaded, named. ``None`` when the corpus is empty."""
    versions = await indexing.all_versions(session)
    if not versions:
        return None
    titles = {
        f"{version.document.short_title or version.document.title} "
        f"({version.language}, v{version.version})"
        for version in versions
    }
    return "; ".join(sorted(titles))


async def retrieve_for_tags(
    session: AsyncSession,
    llm: LLMService,
    tags: tuple[str, ...],
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    case_reference: str | None = None,
    limit: int = 2,
) -> list[dict]:
    """Passages relevant to a flag's regulatory concepts, or nothing."""
    if not tags:
        return []
    if not await corpus_loaded(session):
        return []

    result = await retrieval.search(
        session,
        llm,
        retrieval.Request(
            query=" ".join(tags),
            tax_period_start=period_start,
            tax_period_end=period_end,
            case_id=case_reference,
            top_k=limit,
        ),
    )
    return [
        {
            "source_document": item.document_title,
            "article": item.reference,
            "citation_id": item.citation_id,
            "extract": item.text[:1200],
            "score": item.retrieval_score,
            # Retrieval establishes relevance, never that a condition is met.
            "applicability": Applicability.POTENTIALLY_APPLICABLE,
            "corpus_version": item.version,
            "language": item.language,
            "paragraph": item.paragraph_number,
        }
        for item in result.evidence
    ]


async def period_for(session: AsyncSession, case_id: uuid.UUID) -> tuple[date | None, date | None]:
    """The case's own audit period.

    Read from the case rather than from a document, for the reason stated in
    the working rules: a period taken off an uploaded return silently
    disappears whenever no return has been uploaded, and every version
    resolution then falls back to the current text.
    """
    from ..models import AuditCase

    case = await session.get(AuditCase, case_id)
    if case is None:
        return None, None
    return case.tax_period_from, case.tax_period_to
