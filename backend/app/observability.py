"""Wiring the LLM audit trail to storage.

Kept out of :mod:`app.llm` so that package stays pure LLM infrastructure with no
database knowledge, and out of the audit workflows so business logic carries no
observability code.
"""

import logging
import uuid
from contextvars import ContextVar
from datetime import datetime

from . import model_profile
from .db import SessionLocal
from .llm import LLMService, LLMTrace, LoggingTraceSink, TraceSink
from .models import LLMTraceRecord

logger = logging.getLogger("app.observability")

#: The trace written by the most recent model call *on this task*.
#:
#: ``DatabaseTraceSink.last_trace_id`` answers "what did this sink record last",
#: which is the same question only while calls run one after another. Once two
#: are in flight the last one recorded belongs to whichever finished first, and
#: a narrative would be stamped with another flag's trace - provenance that is
#: wrong rather than missing, which is worse.
#:
#: A context variable is the right shape because that is exactly what asyncio
#: gives each task: ``gather`` copies the context per task, so a value set
#: inside one is invisible to its siblings and to the caller. Each task reads
#: back the trace its own call wrote, however they interleave.
_CURRENT_TRACE: ContextVar[uuid.UUID | None] = ContextVar("current_trace_id", default=None)


def current_trace_id() -> uuid.UUID | None:
    """The trace id written by the last model call on this task, if any."""
    return _CURRENT_TRACE.get()


class CompositeTraceSink:
    """Fans one trace out to several sinks, and to each of them independently.

    Each sink is given the trace regardless of what the ones before it did,
    because the sinks here are not equivalent: one writes a row to a database
    and the other writes a line to the log, and the log is what remains when
    the database is the thing that is unavailable. Fanning out in a bare loop
    meant the first failure took the rest with it, so exactly the sink most
    likely to fail - the one holding a pooled connection - was the one that
    could suppress the record that would have survived.

    Swallowed, but never silently: a sink that could not write says so under
    its own name, and the caller is told nothing, because recording a call
    must not be able to destroy the call. See :meth:`LLMService._record`.
    """

    def __init__(self, *sinks: TraceSink) -> None:
        self._sinks = sinks

    async def record(self, trace: LLMTrace) -> None:
        for sink in self._sinks:
            try:
                await sink.record(trace)
            except Exception as failure:  # noqa: BLE001 - one sink, not the rest
                # The type only, never the message: a database error can quote
                # the connection it failed on, and that string has a password
                # in it.
                logger.warning(
                    "trace_sink_failed sink=%s agent=%s failure=%s",
                    type(sink).__name__,
                    trace.agent,
                    type(failure).__name__,
                )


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
                    finish_reason=trace.finish_reason,
                    response_chars=trace.response_chars,
                    omitted_parameters=list(trace.omitted_parameters),
                    error=trace.error,
                )
            )
            await session.commit()
        self.recorded.append((trace_id, trace))
        _CURRENT_TRACE.set(trace_id)


def build_traced_llm_service() -> tuple[LLMService, DatabaseTraceSink]:
    """An LLMService for one request, tracing to both the log and the database.

    Built on whichever set of models the deployment is currently answering on.
    Read from a cache rather than the database, because this is called on the
    path to every model call; see app.model_profile for what that costs.
    """
    sink = DatabaseTraceSink()
    return (
        LLMService(
            settings=model_profile.settings_now(),
            trace_sink=CompositeTraceSink(LoggingTraceSink(), sink),
        ),
        sink,
    )
