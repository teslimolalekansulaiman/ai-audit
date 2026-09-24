"""Running a regulatory sweep for a case, and reading back what it found.

Kept out of :mod:`app.investigation.orchestrator` deliberately. A round is
cheap, deterministic and re-runnable on every upload; a sweep is none of those -
it reads every article of every resolved instrument and then reads the register
line by line, which is a hundred model calls, not a hundred microseconds.
Folding it into ``run_round`` would make every file upload wait on the corpus
and would re-screen seventy-nine unchanged articles to find out that they are
still unchanged.

So it is an explicit act with its own record. The round says what the numbers
do; the sweep says what the regulations demand of them, and the two are read
together on the same case.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import sweep as engine
from ..ai.investigator import StandInError
from ..llm import LLMService
from ..models import AuditCase
from ..rag import indexing
from . import sweep_store
from .models import InvestigationRound


async def run(
    session: AsyncSession,
    llm: LLMService,
    case_id: uuid.UUID,
    *,
    document_codes: tuple[str, ...] = (),
    only_articles: tuple[int, ...] = (),
) -> dict:
    """Sweep the corpus against this case, store the result, return the view.

    Refuses rather than reports an empty sweep when no corpus is loaded. "We
    checked every article and found nothing" and "there were no articles" are
    different statements, and only the first is a finding about the taxpayer.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    from .enums import EventType
    from .service import record_event

    summary = await indexing.corpus_summary(session)
    if not summary.get("retrievable_chunks"):
        # Recorded even though nothing was screened. "We looked and the corpus
        # is empty" and "nobody looked" are different states of a case, and a
        # finding with no regulatory basis reads very differently depending on
        # which one it was.
        await record_event(
            session,
            case_id=case_id,
            round_number=None,
            event_type=EventType.REGULATORY_SWEEP,
            title="Regulatory sweep could not run: no corpus is loaded",
            detail={"articles_screened": 0, "candidates": 0},
        )
        return {
            "ran": False,
            "reason": (
                "No regulatory corpus is loaded, so no article could be screened. This is "
                "not a clean sweep - nothing was looked at."
            ),
            "candidates": [],
            "coverage": [],
        }

    round_ = await session.scalar(
        select(InvestigationRound)
        .where(InvestigationRound.case_id == case_id)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )

    try:
        result = await engine.run(
            session,
            llm,
            case_id=case_id,
            case_ref=case.case_number,
            document_codes=document_codes,
            only_articles=only_articles,
            # What the last sweep concluded, and what it found. An article whose
            # verdict still stands is carried forward rather than paid for
            # again, which is what makes this affordable on every round - and it
            # arrives with its candidates, because skipping the reading is
            # exactly what would otherwise lose them.
            previous=await sweep_store.last_verdicts(session, case_id),
            found_before=await sweep_store.last_findings(session, case_id),
        )
    except StandInError as refusal:
        # The same shape as the no-corpus refusal above, and for the same
        # reason: an auditor who asks the corpus a question and gets an error
        # page learns nothing about their case. Loading the corpus without
        # configuring a model used to turn this endpoint into a 500 - the sweep
        # got past "there is nothing to screen" and fell over on "there is
        # nothing to screen it with".
        await record_event(
            session,
            case_id=case_id,
            round_number=round_.round_number if round_ else None,
            event_type=EventType.REGULATORY_SWEEP,
            title="Regulatory sweep could not run: no model is configured",
            detail={"articles_screened": 0, "candidates": 0, "corpus": "loaded"},
        )
        await session.commit()
        return {"ran": False, "reason": str(refusal), "candidates": [], "coverage": []}
    record = await sweep_store.store(
        session,
        result,
        case_id=case_id,
        round_id=round_.id if round_ else None,
        round_number=round_.round_number if round_ else 0,
    )
    found = result.as_dict()
    await record_event(
        session,
        case_id=case_id,
        round_number=round_.round_number if round_ else None,
        event_type=EventType.REGULATORY_SWEEP,
        title=f"Regulatory sweep: {len(found.get('candidates') or [])} provision(s) worth testing",
        detail={
            "articles_screened": len(found.get("coverage") or []),
            "candidates": len(found.get("candidates") or []),
        },
    )
    await session.commit()
    return {"ran": True, "sweep_id": str(record.id), **found}


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """The latest sweep, as the workspace reads it.

    Candidates are what an auditor works. The coverage counts sit beside them
    rather than as a list of seventy-nine rows: what was looked at is a question
    an auditor asks about one article, not a screen they read top to bottom.
    """
    record = await sweep_store.latest(session, case_id)
    if record is None:
        return {"swept": False, "candidates": [], "articles_in_scope": 0, "articles_screened": 0}

    await session.refresh(record, ["coverage", "candidates"])
    by_verdict: dict[str, int] = {}
    for item in record.coverage:
        by_verdict[item.verdict] = by_verdict.get(item.verdict, 0) + 1

    return {
        "swept": True,
        "sweep_id": str(record.id),
        "round_number": record.round_number,
        "created_at": record.created_at.isoformat(),
        "articles_in_scope": record.articles_in_scope,
        "articles_screened": record.articles_screened,
        "verdicts": by_verdict,
        "version_resolution": record.version_resolution,
        "notes": record.notes,
        "candidates": [
            {
                "citation_id": c.citation_id,
                "document": c.document_code,
                "article": c.article_number,
                "title": c.article_title,
                "obligation": c.obligation,
                "criteria": c.criteria,
                "dataset": c.dataset,
                "lines_engaged": len(c.engaged_rows),
                "lines_examined": c.lines_examined,
                "lines_undecided": len(c.unclear_rows),
                "population": c.population,
                "amount": str(c.amount),
                "vat_at_risk": str(c.vat_at_risk),
                "disqualifying_facts": list(c.disqualifying_facts),
                "what_would_settle_it": c.what_would_settle_it,
                "examples": c.engaged_rows[:5],
            }
            for c in sorted(record.candidates, key=lambda c: c.vat_at_risk, reverse=True)
        ],
    }


async def article(session: AsyncSession, case_id: uuid.UUID, number: int, *, document_code: str = "") -> dict:
    """What became of one article on this case. The auditor's direct question."""
    rows = await sweep_store.article_history(session, case_id, number, document_code=document_code)
    return sweep_store.describe(rows)
