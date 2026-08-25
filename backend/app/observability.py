"""Wiring the LLM audit trail to storage.

Kept out of :mod:`app.llm` so that package stays pure LLM infrastructure with no
database knowledge, and out of the audit workflows so business logic carries no
observability code.
"""

import uuid
from datetime import datetime

from .db import SessionLocal
from .llm import LLMService, LLMTrace, LoggingTraceSink, TraceSink
from .models import LLMTraceRecord


class CompositeTraceSink:
    """Fans one trace out to several sinks."""

    def __init__(self, *sinks: TraceSink) -> None:
        self._sinks = sinks

    async def record(self, trace: LLMTrace) -> None:
        for sink in self._sinks:
            await sink.record(trace)


class DatabaseTraceSink:
    """Persists traces to ``llm_traces``.

    Each trace is written in its own session and committed immediately, so it
    survives a rollback of the request that produced it. Recorded ids are kept
    so the caller can attach the trace to whatever it generated; instances are
    per-request, so there is no cross-request interleaving.
    """

    def __init__(self) -> None:
        self.recorded: list[tuple[uuid.UUID, LLMTrace]] = []

    @property
    def last_trace_id(self) -> uuid.UUID | None:
        return self.recorded[-1][0] if self.recorded else None

    async def record(self, trace: LLMTrace) -> None:
        trace_id = uuid.uuid4()
        try:
            occurred_at = datetime.fromisoformat(trace.timestamp)
        except ValueError:
            occurred_at = datetime.now(tz=None)

        async with SessionLocal() as session:
            session.add(
                LLMTraceRecord(
                    id=trace_id,
                    role=trace.role,
                    target=trace.target,
                    adapter=trace.adapter,
                    model=trace.model,
                    model_version=trace.model_version,
                    occurred_at=occurred_at,
                    latency_ms=trace.latency_ms,
                    agent=trace.agent,
                    case_reference=trace.case_id,
                    prompt_version=trace.prompt_version,
                    retrieval_sources=list(trace.retrieval_sources),
                    input_tokens=trace.input_tokens,
                    output_tokens=trace.output_tokens,
                    total_tokens=trace.total_tokens,
                    fallback_used=trace.fallback_used,
                    omitted_parameters=list(trace.omitted_parameters),
                    error=trace.error,
                )
            )
            await session.commit()
        self.recorded.append((trace_id, trace))


def build_traced_llm_service() -> tuple[LLMService, DatabaseTraceSink]:
    """An LLMService for one request, tracing to both the log and the database."""
    sink = DatabaseTraceSink()
    return LLMService(trace_sink=CompositeTraceSink(LoggingTraceSink(), sink)), sink
