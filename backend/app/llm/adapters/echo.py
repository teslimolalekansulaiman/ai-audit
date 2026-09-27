"""Offline adapter.

Deterministic, needs no credentials and makes no network call, so tests and
local development can exercise the full stack - agents, RAG, tracing - without
a model behind it. Never intended for production use.
"""

import hashlib
import json

from ..types import CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult, TokenUsage
from .base import LLMAdapter

#: Fixed width for the pseudo-embeddings below.
ECHO_DIMENSIONS = 16

#: Said in full wherever an echo reply is displayed, so a placeholder is never
#: mistaken for analysis.
STAND_IN_NOTE = "No model was called. This is the offline stand-in adapter."


class EchoAdapter(LLMAdapter):
    name = "echo"

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        # A digest rather than the prompt itself: the reply is stored and shown,
        # and the prompt carries case figures that do not belong in either.
        digest = hashlib.sha256(
            "\n".join(f"{m.role}:{m.content}" for m in request.messages).encode()
        ).hexdigest()[:12]
        text = (
            json.dumps({"stand_in": True, "note": STAND_IN_NOTE, "prompt_digest": digest})
            if request.json_output
            else f"[{self.name}:{request.model}] {STAND_IN_NOTE} (prompt {digest})"
        )
        # No tool calls, deliberately. The stand-in cannot decide what would be
        # worth looking up, and a fabricated request would send a caller's loop
        # off to fetch figures on the strength of nothing. An empty tuple is how
        # a caller reads "answered without asking", which is the truth here.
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
