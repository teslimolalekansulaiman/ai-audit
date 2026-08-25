"""Offline adapter.

Deterministic, needs no credentials and makes no network call, so tests and
local development can exercise the full stack - agents, RAG, tracing - without
a model behind it. Never intended for production use.
"""

import hashlib

from ..types import CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, TokenUsage
from .base import LLMAdapter

#: Fixed width for the pseudo-embeddings below.
ECHO_DIMENSIONS = 16


class EchoAdapter(LLMAdapter):
    name = "echo"

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        last_user = next(
            (message.content for message in reversed(request.messages) if message.role == "user"),
            "",
        )
        text = (
            f'{{"echo": "{last_user[:120]}"}}'
            if request.json_output
            else f"[echo:{request.model}] {last_user[:400]}"
        )
        return CompletionResult(
            text=text,
            model=request.model,
            model_version=f"{request.model}-echo",
            usage=TokenUsage(
                input_tokens=sum(len(m.content.split()) for m in request.messages),
                output_tokens=len(text.split()),
            ),
            finish_reason="stop",
        )

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        dimensions = request.dimensions or ECHO_DIMENSIONS
        vectors = tuple(self._vector(text, dimensions) for text in request.inputs)
        return EmbeddingResult(
            vectors=vectors,
            model=request.model,
            usage=TokenUsage(input_tokens=sum(len(t.split()) for t in request.inputs)),
        )

    @staticmethod
    def _vector(text: str, dimensions: int) -> tuple[float, ...]:
        """Hash-derived unit vector: stable across runs, similar for similar text."""
        counts = [0.0] * dimensions
        for token in text.lower().split():
            digest = hashlib.sha256(token.encode()).digest()
            counts[digest[0] % dimensions] += 1.0
        norm = sum(value * value for value in counts) ** 0.5
        return tuple(value / norm for value in counts) if norm else tuple(counts)
