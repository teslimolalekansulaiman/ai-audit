"""Reordering candidates, when it earns its place.

Off by default. A reranker is a second model in the retrieval path: it costs a
round trip per query and it makes the ordering harder to explain, and neither
is worth paying unless the benchmark shows it finding provisions the fusion
missed. Turn it on, run :mod:`app.rag.evaluation`, and keep it only if the
numbers move.

When it is on, it may only reorder. It receives passages and returns scores; it
never returns text, never adds a candidate, and never sees anything it could
put into an answer. Retrieval and reasoning stay separate, and this is where
that separation is easiest to lose.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..llm import CallContext, LLMService, ModelRole, system, user

#: What the reranker is asked. Deliberately not a prompt template in
#: app.ai.prompts: that module holds the prompts that produce audit content,
#: and this produces an ordering.
_INSTRUCTION = (
    "You are ordering regulatory passages by how directly they answer a question. "
    "You are not answering the question and you are not judging whether anyone has "
    "complied with anything. For each passage return a relevance score from 0 to 3: "
    "3 means the passage states the rule the question asks about, 2 that it bears "
    "on it, 1 that it is related but does not answer it, 0 that it is not relevant. "
    "Return a JSON object mapping each citation id exactly as given to its integer "
    "score. Do not add ids, do not omit ids, and do not return any other key."
)


@dataclass(frozen=True, slots=True)
class Scored:
    citation_id: str
    score: float


async def rerank(
    llm: LLMService,
    question: str,
    passages: list[tuple[str, str]],
    *,
    case_id: str | None = None,
) -> list[Scored]:
    """Scores ``(citation_id, text)`` pairs. Empty on any failure.

    An empty result means the fusion ordering stands. A reranker that cannot be
    reached must not be able to empty a result set - the passages were found,
    and the question of what order to show them in is the smaller one.
    """
    if not passages:
        return []

    import json

    listing = "\n\n".join(f"[{citation}]\n{text[:1200]}" for citation, text in passages)
    try:
        result = await llm.complete(
            role=ModelRole.RAG_GENERATION,
            messages=[system(_INSTRUCTION), user(f"Question: {question}\n\nPassages:\n{listing}")],
            json_output=True,
            context=CallContext(agent="rag_rerank", case_id=case_id),
        )
        payload = json.loads(result.text)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []
    allowed = {citation for citation, _ in passages}
    scored: list[Scored] = []
    for citation, value in payload.items():
        # A score for an id that was not sent is discarded rather than trusted:
        # the reranker's only job is to order what it was given.
        if citation in allowed and isinstance(value, int | float):
            scored.append(Scored(citation, max(0.0, min(3.0, float(value))) / 3.0))
    return scored
