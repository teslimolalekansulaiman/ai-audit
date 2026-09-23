"""Measuring whether the right article comes back for the platform's own checks.

The wrong articles went unnoticed for a long time, and the reason is that
nothing measured them. :mod:`app.rag.evaluation` has scored retrieval against a
file of questions since it was written; what it never scored was the questions
this platform actually asks.

Forty-eight of its checks carry an article somebody wrote down - nineteen of the
schedule's twenty-seven rules, transcribed verbatim from the approved document,
and every reconciliation from its own catalogue. For those, retrieval is right or
wrong in a way that can be counted:

    the check, asked as a question about a requirement
      -> the retrieval pipeline
      = did the article somebody chose come back, and where

Three properties this is careful about, because a benchmark that flatters the
system it measures is worse than none:

**The cases are derived, never written.** They come off the registries on every
run, so a rule whose article changes changes the expected answer with it. A file
of cases would drift from the checks it claims to measure and nothing would say
so.

**A rule the schedule left without an article is excluded, not scored as an
abstention.** The benchmark reads an empty expectation as "the corpus should
return nothing", and that is not what a blank column means: the schedule
recorded no article, which says nothing about whether one exists. Scoring those
as abstentions would reward retrieval for finding nothing about eight rules that
may well be founded on something.

**Agreement is reported per surface.** A system that finds the reconciliations'
articles and misses the schedule's is not eighty per cent right; it is right
about one kind of question and wrong about another, and the average hides which.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..llm.service import LLMService
from ..rag.evaluation.runner import Case, run
from . import checks

#: The instrument the declared articles belong to. Both sources write about the
#: Implementing Regulations, so a declared "Article 50" is VAT_IR article 50.
DOCUMENT_CODE = "VAT_IR"


def cases() -> list[Case]:
    """One benchmark case per check whose article somebody already recorded."""
    return [
        Case(
            id=check.code,
            category=check.surface,
            language="en",
            question=check.subject.question,
            expected=[(DOCUMENT_CODE, number) for number in check.declared_numbers],
            rationale=(
                f"{check.title}. The article is {', '.join(check.declared)}, recorded in "
                f"{check.declared_source}."
            ),
        )
        for check in checks.with_declared_basis()
    ]


async def measure(
    session: AsyncSession,
    llm: LLMService,
    *,
    top_k: int = 5,
    rerank: bool | None = None,
) -> dict[str, Any]:
    """Scores retrieval over every check whose correct article is on record.

    Calls no reasoning model - only the embedding one - so a run is cheap enough
    to do on every corpus change, which is when the answer can move.
    """
    built = cases()
    outcome = await run(session, llm, top_k=top_k, rerank=rerank, cases=built)
    outcome["about"] = (
        f"{len(built)} of the platform's own checks, scored against the article recorded for "
        "each. Derived from the registries, so the expected answers cannot drift from the "
        "checks they measure."
    )
    return outcome


__all__ = ["DOCUMENT_CODE", "cases", "measure"]
