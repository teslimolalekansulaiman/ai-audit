"""Hypotheses are asked for all at once, and each keeps its own provenance.

A round spent its time in one place: one model call per flag, awaited in turn.
Against a reasoning model each averages around a hundred seconds, so eleven
flags is eighteen minutes - past the platform's own request timeout, at which
point the work is killed and discarded having been paid for in full.

The flags are independent. No hypothesis reads another's, so the calls can
overlap, and the only thing that made this more than a semaphore is provenance.

``DatabaseTraceSink.last_trace_id`` answers "what did this sink record last".
While calls run one after another that is the same question as "what did my
call record"; the moment two overlap it is not, and a narrative gets stamped
with another flag's trace. Wrong provenance rather than missing, which is the
worse of the two - it reads as a fact about which model said what.

So each task reads its own trace id from a context variable, which is exactly
the shape asyncio gives a task: gather copies the context per task, a value set
inside one is invisible to its siblings, and each reads back what its own call
wrote however they interleave.
"""

import asyncio
import uuid

import pytest

from app.observability import DatabaseTraceSink, current_trace_id

pytestmark = pytest.mark.anyio


class TestTheTraceIsThisTasksOwn:
    """The reason this needed more than a semaphore."""

    async def test_a_task_reads_back_its_own_trace(self, session):
        """Two sinks recording concurrently do not see each other's ids."""
        recorded: dict[str, uuid.UUID | None] = {}

        async def call(name: str, delay: float) -> None:
            sink = DatabaseTraceSink()
            await sink.record(_trace(agent=name))
            # Whatever else records while this task sleeps must not change
            # what this task reads back.
            await asyncio.sleep(delay)
            recorded[name] = current_trace_id()

        # The slow one records first and reads last - the ordering that makes a
        # shared "most recent" answer wrong.
        await asyncio.gather(call("slow", 0.05), call("fast", 0.0))

        assert recorded["slow"] != recorded["fast"]
        assert recorded["slow"] is not None
        assert recorded["fast"] is not None

    async def test_the_id_read_back_is_the_one_that_was_stored(self, session):
        sink = DatabaseTraceSink()
        await sink.record(_trace(agent="case_chat"))
        assert current_trace_id() == sink.last_trace_id

    async def test_a_task_that_made_no_call_reads_nothing(self):
        """Absent, not inherited from whoever ran before."""

        async def untouched() -> uuid.UUID | None:
            return current_trace_id()

        assert await untouched() is None

    async def test_a_sibling_task_does_not_inherit_a_later_set(self, session):
        """gather copies the context in; it does not copy values back out."""
        before = current_trace_id()

        async def call() -> None:
            sink = DatabaseTraceSink()
            await sink.record(_trace(agent="flag_hypothesis"))

        await asyncio.gather(call())
        assert current_trace_id() == before, "a task's trace must not leak to its caller"


def _trace(*, agent: str):
    """One trace, in the shape the sink stores."""
    from app.llm import LLMTrace

    return LLMTrace(
        role="AUDIT_REASONING_MODEL",
        target="echo",
        adapter="scripted",
        model="test-model",
        model_version=None,
        timestamp="2026-09-20T00:00:00+00:00",
        latency_ms=1,
        agent=agent,
        case_id="VAT-2026-00001",
        prompt_version="1.0.0",
        retrieval_sources=(),
        input_tokens=1,
        output_tokens=1,
        total_tokens=2,
        fallback_used=False,
        omitted_parameters=(),
        error=None,
    )
