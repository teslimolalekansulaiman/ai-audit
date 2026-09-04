"""Persisting a regulatory sweep, and answering questions from what was stored.

The sweep itself is in :mod:`app.ai.sweep` and knows nothing about tables. This
is the other half: it writes what happened, and it answers the auditor's
question about an article from that record rather than from a model.

That separation is the point. "Did you go through Article 50?" asked of a model
gets an answer shaped like a memory - fluent, plausible, and unfalsifiable. Asked
of this table it gets the verdict, the reason, how many lines were read and how
many could not be decided, which is a thing an auditor can disagree with.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import sweep as engine
from ..ai.prompts import ARTICLE_EXAMINATION, ARTICLE_SCREENING, LINE_CLASSIFICATION
from .models import ArticleCoverage, RegulatoryCandidate, RegulatorySweep


def _rows(verdicts: list[engine.LineVerdict]) -> list[dict]:
    return [{"ref": v.ref, "row_id": str(v.row_id), "reason": v.reason} for v in verdicts]


async def store(
    session: AsyncSession,
    result: engine.SweepResult,
    *,
    case_id: uuid.UUID,
    round_id: uuid.UUID | None = None,
    round_number: int = 0,
) -> RegulatorySweep:
    """Write the sweep, its coverage and its candidates.

    Coverage is written for every article in scope, not only the ones that
    produced something. A table holding only the articles that fired would
    answer "what did you find" and leave "what did you look at" to memory.
    """
    record = RegulatorySweep(
        case_id=case_id,
        round_id=round_id,
        round_number=round_number,
        version_resolution=result.versions.as_dict() if result.versions else {},
        articles_in_scope=len(result.coverage),
        articles_screened=result.screened,
        notes=list(result.notes),
        prompt_versions={
            ARTICLE_SCREENING.name: ARTICLE_SCREENING.version,
            ARTICLE_EXAMINATION.name: ARTICLE_EXAMINATION.version,
            LINE_CLASSIFICATION.name: LINE_CLASSIFICATION.version,
        },
    )
    session.add(record)
    await session.flush()

    for item in result.coverage:
        session.add(
            ArticleCoverage(
                sweep_id=record.id,
                case_id=case_id,
                citation_id=item.citation_id,
                document_code=item.document_code,
                article_number=item.article_number,
                article_title=item.article_title,
                verdict=item.verdict.value,
                obligation=item.obligation,
                reason=item.reason,
                method=item.method.value if item.method else None,
                lines_examined=item.lines_examined,
                lines_unclear=item.lines_unclear,
                produced_candidate=item.candidate,
                text_truncated=item.truncated,
            )
        )

    for candidate in result.candidates:
        session.add(
            RegulatoryCandidate(
                sweep_id=record.id,
                case_id=case_id,
                citation_id=candidate.citation_id,
                document_code=candidate.document_code,
                article_number=candidate.article_number,
                article_title=candidate.article_title,
                obligation=candidate.obligation,
                rule=candidate.rule,
                criteria=candidate.criteria,
                dataset=candidate.dataset,
                disqualifying_facts=list(candidate.disqualifying_facts),
                what_would_settle_it=candidate.what_would_settle_it,
                engaged_rows=_rows(candidate.engaged),
                excluded_rows=_rows(candidate.excluded),
                unclear_rows=_rows(candidate.unclear),
                lines_examined=candidate.lines_examined,
                population=candidate.population,
                amount=candidate.amount,
                vat_at_risk=candidate.vat_at_risk,
            )
        )

    await session.flush()
    return record


async def latest(session: AsyncSession, case_id: uuid.UUID) -> RegulatorySweep | None:
    return await session.scalar(
        select(RegulatorySweep)
        .where(RegulatorySweep.case_id == case_id)
        .order_by(RegulatorySweep.created_at.desc())
        .limit(1)
    )


async def article_history(
    session: AsyncSession,
    case_id: uuid.UUID,
    article_number: int,
    *,
    document_code: str = "",
) -> list[ArticleCoverage]:
    """What became of one article on this case, most recent sweep first.

    Returns every matching row rather than one: the number alone is ambiguous
    across instruments - the VAT Law and its Implementing Regulations both have
    an Article 50, and they are unrelated - so the caller is handed both and
    says so, instead of one being silently chosen.
    """
    query = (
        select(ArticleCoverage)
        .join(RegulatorySweep, RegulatorySweep.id == ArticleCoverage.sweep_id)
        .where(ArticleCoverage.case_id == case_id)
        .where(ArticleCoverage.article_number == article_number)
        .order_by(RegulatorySweep.created_at.desc())
    )
    if document_code:
        query = query.where(ArticleCoverage.document_code == document_code.upper())
    return list((await session.execute(query)).scalars().all())


async def candidates(session: AsyncSession, case_id: uuid.UUID) -> list[RegulatoryCandidate]:
    record = await latest(session, case_id)
    if record is None:
        return []
    return list(
        (
            await session.execute(
                select(RegulatoryCandidate)
                .where(RegulatoryCandidate.sweep_id == record.id)
                .order_by(RegulatoryCandidate.vat_at_risk.desc())
            )
        )
        .scalars()
        .all()
    )


def describe(rows: list[ArticleCoverage]) -> dict:
    """One article's record in the shape a chat answer is built from.

    Deliberately not prose. The tool returns what was recorded and the model
    writes the sentence, so a claim about coverage cannot be produced without a
    row behind it.
    """
    return {
        "found": bool(rows),
        "articles": [
            {
                "citation_id": row.citation_id,
                "document": row.document_code,
                "article": row.article_number,
                "title": row.article_title,
                "verdict": row.verdict,
                "obligation": row.obligation,
                "reason": row.reason,
                "method": row.method,
                "lines_examined": row.lines_examined,
                "lines_undecided": row.lines_unclear,
                "produced_candidate": row.produced_candidate,
                "article_text_truncated": row.text_truncated,
            }
            for row in rows
        ],
        "note": (
            "This is the stored record of a sweep, not a recollection. An article with "
            "verdict NO_OBLIGATION was read and found to impose nothing testable on a "
            "taxpayer; NOT_TESTABLE means it does impose something and this file could "
            "not answer it; NOT_SCREENED means it was never reached."
            if rows
            else "No sweep on this case has covered that article number."
        ),
    }
