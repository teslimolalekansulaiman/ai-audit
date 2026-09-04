"""The embedding gateway.

Thin on purpose. It resolves the configured embedding model through
:class:`~app.llm.LLMService`, batches, and records what the vectors were
produced by - and it knows nothing about which model that is.

What it does own is the one failure that has to be loud. Vectors from two
models are not comparable, and mixing them does not raise anything: retrieval
simply returns different passages, with scores that look exactly as convincing.
So the model that produced a vector is stored with it, a query is only ever
compared against vectors from the model that is configured *now*, and a corpus
with no vectors under that model is reported as needing re-embedding rather
than searched with whatever is there.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ..llm import CallContext, LLMService, ModelRole

#: Texts per request where the operator has declared nothing. Large enough to
#: be worth a round trip, small enough that one oversized batch does not fail a
#: whole ingestion - and overridden by LLM_EMBEDDING_BATCH_SIZE, because how
#: many inputs a platform honours is a property of the platform.
BATCH_SIZE = 64


class EmbeddingCountMismatch(RuntimeError):
    """The platform returned a different number of vectors than texts sent.

    Its own paragraph because of how it fails otherwise. A platform that embeds
    only the first input and returns one vector answers HTTP 200 with a
    well-formed body; nothing in it says the other sixty-three were discarded.
    Zipping vectors onto chunks then stores one and drops the rest, or - worse,
    where the counts happen to line up across batches - stores each chunk
    against another chunk's vector. The corpus reports itself ingested either
    way, and retrieval returns confident, wrong articles.

    So the count is checked on every request, and a mismatch stops the
    ingestion naming the numbers and the setting that fixes it.
    """


class EmbeddingUnavailable(RuntimeError):
    """The corpus holds no vectors under the configured embedding model."""


@dataclass(frozen=True, slots=True)
class Binding:
    """Which model a set of vectors was produced by."""

    model: str
    dimensions: int

    def describe(self) -> dict[str, object]:
        return {"model": self.model, "dimensions": self.dimensions}


@dataclass(frozen=True, slots=True)
class Embedded:
    vectors: tuple[tuple[float, ...], ...]
    binding: Binding


def configured_model(llm: LLMService) -> str:
    """The embedding model retrieval will use. Configuration, never a literal."""
    return llm.model_for(ModelRole.EMBEDDING).model


async def embed(
    llm: LLMService,
    texts: list[str],
    *,
    purpose: str,
    case_id: str | None = None,
) -> Embedded:
    """Embeds texts, in batches, under the configured model."""
    if not texts:
        return Embedded((), Binding(configured_model(llm), 0))

    size = llm.embedding_batch_size
    batches = [texts[start : start + size] for start in range(0, len(texts), size)]

    # Concurrency exists for one case: a platform that honours a batch of one.
    # A few thousand chunks at one round trip each runs past the request
    # timeout, and an ingestion that times out leaves nothing behind. Ordered
    # results, so a vector is never paired with another chunk's text.
    limit = asyncio.Semaphore(llm.embedding_concurrency)

    async def run(batch: list[str]):
        async with limit:
            result = await llm.embed(texts=batch, context=CallContext(agent=purpose, case_id=case_id))
        if len(result.vectors) != len(batch):
            raise EmbeddingCountMismatch(
                f"{len(batch)} text(s) were sent for embedding and "
                f"{len(result.vectors)} vector(s) came back. This platform does "
                f"not embed a batch of that size. Set LLM_EMBEDDING_BATCH_SIZE "
                f"to what it honours - one, where it embeds only the first input."
            )
        return result

    results = await asyncio.gather(*(run(batch) for batch in batches))

    vectors: list[tuple[float, ...]] = []
    model = configured_model(llm)
    dimensions = 0
    for result in results:
        vectors.extend(result.vectors)
        model = result.model or model
        dimensions = result.dimensions or dimensions

    return Embedded(tuple(vectors), Binding(model, dimensions))


def unavailable_message(model: str, counts: dict[str, int]) -> str:
    """What to tell an operator whose corpus was embedded by another model."""
    held = ", ".join(f"{name} ({count} chunk(s))" for name, count in sorted(counts.items()))
    return (
        f"No chunk is embedded under '{model}', which is the model retrieval is configured to use. "
        + (f"The corpus holds vectors from: {held}. " if held else "The corpus holds no vectors at all. ")
        + "Vectors are not comparable across models, so searching the ones that are there would "
        "return confident and wrong results. Re-embed the corpus under the configured model, or "
        "restore the previous EMBEDDING_MODEL. Changing the generation model needs neither."
    )
