"""The retrieval benchmark.

Cases are scored on the provisions retrieved, not on the answer generated: no
model is called except the embedding one, so a run is fast, cheap and
reproducible, and a regression points at the stage that caused it.

Five metrics, and the fifth is the one most easily forgotten:

``recall@k``   was an expected article among the first k results
``mrr``        one over the rank of the first expected article
``precision``  what share of what came back was expected
``exact``      for a question naming an article, did that article come first
``abstained``  for a question with no answer in the corpus, did the system
               return nothing

A system that scores well on the first four and badly on the last has learned
to always answer, which for a regulatory tool is a defect rather than a
trade-off: an invented basis is worse than an admitted gap.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ...llm import LLMService
from .. import embeddings, indexing, retrieval
from ..config import get_rag_settings

CASES_PATH = Path(__file__).with_name("cases.json")

METRICS = ("recall@1", "recall@3", "recall@5", "mrr", "precision@5")


@dataclass(slots=True)
class Case:
    """One question, and what should have come back for it."""

    id: str
    category: str
    language: str
    question: str
    #: ``(document_code, article_number)`` pairs. Empty means the corpus should
    #: return nothing - a question the loaded instruments do not answer.
    expected: list[tuple[str, int]] = field(default_factory=list)
    #: Why this case is here and why the expected answer is the expected one.
    rationale: str = ""
    tax_period_start: date | None = None
    tax_period_end: date | None = None
    preferred_language: str = ""
    #: Set where the question should reach a specific instrument.
    document_codes: list[str] = field(default_factory=list)

    @property
    def expects_nothing(self) -> bool:
        return not self.expected


def load_cases(path: Path | None = None) -> list[Case]:
    """Reads the evaluation dataset.

    Kept as a file in the repository rather than in the database, so a change
    to what the system is expected to retrieve is reviewed like a change to
    what it does.
    """
    raw = json.loads((path or CASES_PATH).read_text(encoding="utf-8"))
    cases = []
    for entry in raw["cases"]:
        cases.append(
            Case(
                id=entry["id"],
                category=entry["category"],
                language=entry.get("language", "en"),
                question=entry["question"],
                expected=[
                    (item["document_code"], int(item["article_number"])) for item in entry.get("expected", [])
                ],
                rationale=entry.get("rationale", ""),
                tax_period_start=_date(entry.get("tax_period_start")),
                tax_period_end=_date(entry.get("tax_period_end")),
                preferred_language=entry.get("preferred_language", ""),
                document_codes=entry.get("document_codes", []),
            )
        )
    return cases


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


async def run(
    session: AsyncSession,
    llm: LLMService,
    *,
    categories: tuple[str, ...] = (),
    top_k: int = 5,
    rerank: bool | None = None,
    path: Path | None = None,
    cases: Sequence[Case] | None = None,
) -> dict[str, Any]:
    """Scores every case and returns the metrics with the per-case detail.

    ``cases`` runs a set the caller built instead of the file's. The platform's
    own checks are a benchmark nobody had run: forty-eight of them carry an
    article somebody wrote down, so retrieval over them is right or wrong in a
    way that can be counted rather than argued about. They are derived from the
    registries on every run, so they cannot drift from the checks they measure -
    which is the one thing a file of cases cannot promise.
    """
    settings = get_rag_settings()
    cases = list(cases) if cases is not None else load_cases(path)
    if categories:
        cases = [case for case in cases if case.category in categories]

    outcomes: list[dict[str, Any]] = []
    for case in cases:
        result = await retrieval.search(
            session,
            llm,
            retrieval.Request(
                query=case.question,
                tax_period_start=case.tax_period_start,
                tax_period_end=case.tax_period_end,
                preferred_language=case.preferred_language,
                document_codes=tuple(case.document_codes),
                top_k=max(top_k, 5),
                rerank=rerank,
            ),
            settings=settings,
        )
        outcomes.append(_score(case, result, top_k))

    return {
        "embedding_model": embeddings.configured_model(llm),
        "corpus": await indexing.corpus_summary(session),
        "configuration": {**settings.describe(), "top_k_evaluated": top_k, "rerank": rerank},
        "metrics": _aggregate(outcomes),
        "by_category": _by_category(outcomes),
        "cases": outcomes,
    }


def _score(case: Case, result: retrieval.Result, top_k: int) -> dict[str, Any]:
    retrieved = [
        (item.document_code, item.article_number, item.citation_id, round(item.retrieval_score, 5))
        for item in result.evidence
    ]
    ranked = [(code, number) for code, number, _, _ in retrieved]
    expected = set(case.expected)

    first_hit = next((position for position, pair in enumerate(ranked, start=1) if pair in expected), None)
    hits = sum(1 for pair in ranked[:top_k] if pair in expected)

    outcome: dict[str, Any] = {
        "id": case.id,
        "category": case.category,
        "language": case.language,
        "question": case.question,
        "rationale": case.rationale,
        "expected": [{"document_code": code, "article_number": number} for code, number in case.expected],
        "retrieved": [
            {"document_code": code, "article_number": number, "citation_id": citation, "score": score}
            for code, number, citation, score in retrieved
        ],
        "notes": result.notes,
        "expects_nothing": case.expects_nothing,
    }

    if case.expects_nothing:
        # Scored on abstention. Anything returned is a miss, and the count is
        # reported so a near-miss reads differently from a confident wrong answer.
        outcome.update(
            {
                "abstained": not retrieved,
                "recall@1": None,
                "recall@3": None,
                "recall@5": None,
                "mrr": None,
                "precision@k": None,
                "passed": not retrieved,
            }
        )
        return outcome

    outcome.update(
        {
            "abstained": None,
            "first_hit_rank": first_hit,
            "recall@1": bool(first_hit == 1),
            "recall@3": bool(first_hit is not None and first_hit <= 3),
            "recall@5": bool(first_hit is not None and first_hit <= 5),
            "mrr": (1.0 / first_hit) if first_hit else 0.0,
            "precision@k": (hits / min(top_k, len(ranked))) if ranked else 0.0,
            "expected_found": sorted(
                {f"{code} art. {number}" for code, number in expected if (code, number) in ranked}
            ),
            "expected_missed": sorted(
                {f"{code} art. {number}" for code, number in expected if (code, number) not in ranked}
            ),
            "passed": bool(first_hit is not None and first_hit <= 3),
        }
    )
    return outcome


def _aggregate(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    answerable = [item for item in outcomes if not item["expects_nothing"]]
    unanswerable = [item for item in outcomes if item["expects_nothing"]]

    def mean(key: str) -> float | None:
        values = [float(item[key]) for item in answerable if item.get(key) is not None]
        return round(sum(values) / len(values), 4) if values else None

    return {
        "cases": len(outcomes),
        "answerable_cases": len(answerable),
        "recall@1": mean("recall@1"),
        "recall@3": mean("recall@3"),
        "recall@5": mean("recall@5"),
        "mrr": mean("mrr"),
        "precision@5": mean("precision@k"),
        "no_answer_cases": len(unanswerable),
        "abstained_correctly": sum(1 for item in unanswerable if item["abstained"]),
        "passed": sum(1 for item in outcomes if item["passed"]),
    }


def _by_category(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for outcome in outcomes:
        groups.setdefault(outcome["category"], []).append(outcome)
    return {category: _aggregate(items) for category, items in sorted(groups.items())}
