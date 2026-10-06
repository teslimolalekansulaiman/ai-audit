"""A trace that cannot be written must not take the answer down with it.

Enrichment going concurrent opened a path that did not exist while the calls
ran one after another. Twelve hypotheses and their retrievals want more
database connections at once than the pool holds - the default pool is five
with ten of overflow, and a retrieval holds one for its whole length while the
trace sink opens another beside it - and when the pool gives up it raises.

Where it raised mattered. ``LLMService._record`` awaited the sink with nothing
around it, so a pool timeout unwound out of the completion, past the agent, and
into the caller's own ``except Exception`` - the one that reads a failed call as
a model that would not answer. The content was already in hand and already paid
for, and it was discarded, with no error attributable to the model because the
model had not failed. An observability failure in the costume of a silent one.

So: recording is allowed to fail, the caller is not told, and the failure is
visible in the log under the name of the sink that could not write.
"""

import logging

import pytest

from app.llm import LLMTrace
from app.observability import CompositeTraceSink

pytestmark = pytest.mark.anyio


class Broken:
    """A sink that cannot write - a pool with nothing left to give."""

    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure or TimeoutError("QueuePool limit of size 5 overflow 10 reached")
        self.attempts = 0

    async def record(self, trace: LLMTrace) -> None:
        self.attempts += 1
        raise self.failure


class Counting:
    """A sink that works, standing after a broken one."""

    def __init__(self) -> None:
        self.seen: list[LLMTrace] = []

    async def record(self, trace: LLMTrace) -> None:
        self.seen.append(trace)


class TestOneSinkDoesNotTakeTheOthers:
    async def test_a_later_sink_still_receives_the_trace(self):
        """The log is what remains when the database is the thing that is down."""
        broken, working = Broken(), Counting()
        await CompositeTraceSink(broken, working).record(_trace())
        assert broken.attempts == 1
        assert len(working.seen) == 1, "a failing sink must not suppress the one after it"

    async def test_the_caller_is_not_told(self):
        await CompositeTraceSink(Broken()).record(_trace())

    async def test_the_failure_is_named_in_the_log(self, caplog):
        with caplog.at_level(logging.WARNING, logger="app.observability"):
            await CompositeTraceSink(Broken()).record(_trace())
        assert "trace_sink_failed" in caplog.text
        assert "Broken" in caplog.text
        assert "TimeoutError" in caplog.text

    async def test_the_log_line_does_not_carry_the_error_message(self, caplog):
        """A database error quotes the connection it failed on, password included."""
        leaky = Broken(TimeoutError("connect to postgresql://audit:hunter2@10.0.0.3/audit"))
        with caplog.at_level(logging.WARNING, logger="app.observability"):
            await CompositeTraceSink(leaky).record(_trace())
        assert "hunter2" not in caplog.text
        assert "postgresql://" not in caplog.text


class TestTheServiceSurvivesASinkThatCannotWrite:
    """The guarantee at the point where the service hands its trace over."""

    async def test_a_call_returns_its_answer_though_the_trace_was_lost(self):
        result = await _complete(Broken())
        assert result.text, "the answer was in hand and must not be discarded"

    async def test_the_lost_trace_is_reported_under_the_role_that_lost_it(self, caplog):
        with caplog.at_level(logging.WARNING, logger="app.llm.service"):
            await _complete(Broken())
        assert "llm_trace_unrecorded" in caplog.text
        assert "AUDIT_REASONING_MODEL" in caplog.text
        assert "flag_hypothesis" in caplog.text
        assert "TimeoutError" in caplog.text

    async def test_the_log_line_does_not_carry_the_error_message(self, caplog):
        leaky = Broken(TimeoutError("connect to postgresql://audit:hunter2@10.0.0.3/audit"))
        with caplog.at_level(logging.WARNING, logger="app.llm.service"):
            await _complete(leaky)
        assert "hunter2" not in caplog.text


class TestTheBoundsAreWhatThePoolCanCarry:
    """Neither constant was asserted anywhere, and both are load-bearing.

    The citation bound is not a throughput preference: a retrieval holds a
    session from its embedding through its vector search, and the trace sink
    opens a second one beside it, so n retrievals ask for 1 + 2n connections
    against a pool of fifteen. Eight asks for seventeen. Four asks for nine and
    leaves room for the hypotheses to land together, which they do - they start
    together and their latencies are alike.
    """

    def test_citations_stay_within_the_pool(self):
        """The bound moved when the citation path did, and the arithmetic did
        not: establishing a basis retrieves, so it holds the same two
        connections per call that the tag search it replaced did."""
        from sqlalchemy.pool import AsyncAdaptedQueuePool

        from app.db import engine
        from app.investigation.basis_service import CONCURRENCY

        pool = engine.pool
        if not isinstance(pool, AsyncAdaptedQueuePool):
            pytest.skip("a pool without a ceiling cannot be exceeded")
        ceiling = pool.size() + pool._max_overflow
        assert 1 + 2 * CONCURRENCY <= ceiling, (
            f"{CONCURRENCY} retrievals want {1 + 2 * CONCURRENCY} "
            f"connections against a ceiling of {ceiling}; raise the pool, not just "
            "the semaphore"
        )

    def test_the_hypothesis_bound_is_the_gateways_and_is_stated(self):
        from app.investigation.service import HYPOTHESIS_CONCURRENCY

        assert 1 <= HYPOTHESIS_CONCURRENCY <= 20


async def _complete(sink):
    """One completion against the echo adapter, tracing to the given sink."""
    from app.llm import LLMService, LLMSettings, ModelRole, user
    from app.llm.adapters.echo import EchoAdapter
    from app.llm.types import CallContext

    service = LLMService(
        LLMSettings(llm_target="echo", llm_default_model="test-model"),
        adapter=EchoAdapter(),
        trace_sink=sink,
    )
    return await service.complete(
        role=ModelRole.AUDIT_REASONING,
        messages=[user("explain this flag")],
        context=CallContext(agent="flag_hypothesis", case_id="VAT-2026-00001", prompt_version="1.0.0"),
    )


def _trace() -> LLMTrace:
    return LLMTrace(
        role="AUDIT_REASONING_MODEL",
        target="echo",
        adapter="scripted",
        model="test-model",
        model_version=None,
        timestamp="2026-09-20T00:00:00+00:00",
        latency_ms=1,
        agent="flag_hypothesis",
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


class TestTheRegulatoryLayerDoesNotTakeTheRoundDown:
    """The same lesson, one layer up, and the promise was already written.

    `basis_service`'s module docstring opens with it: "Nothing here raises. A
    corpus that is not loaded, a model that cannot be reached, a retrieval that
    fails: each produces a basis that says so. A round must not fail because the
    regulations could not be searched."

    It was kept inside `establish`, which guards the model call, and nowhere
    else. Everything around it - resolving which corpus version applies, reading
    what is already held, storing what came back - was unguarded, so a defect
    there went up through `enrich_round`, through the round route, and onto the
    auditor's screen as a crash over a round that had already done its
    deterministic work and committed it. What they saw was "The investigation
    stopped. Explaining each finding - 1 of 2 - stopped here."

    A promise in a docstring that nothing enforces is a promise that breaks.
    """

    async def _ensure(self, monkeypatch, failure):
        from app.investigation import basis_service

        async def broken(*_args, **_kwargs):
            raise failure

        monkeypatch.setattr(basis_service, "_ensure", broken)
        return await basis_service.ensure(None, None, ["PR-BLK-001", "BNK-BAL-001"])

    async def test_a_defect_in_the_orchestration_does_not_raise(self, monkeypatch):
        found = await self._ensure(monkeypatch, AttributeError("'NoneType' object has no attribute 'x'"))

        assert set(found) == {"PR-BLK-001", "BNK-BAL-001"}

    async def test_every_code_comes_back_saying_it_was_not_established(self, monkeypatch):
        """Not silence. A round whose bases failed and reported nothing is
        indistinguishable from one where the regulations founded nothing, which
        is the false pass rule 2 exists to refuse."""
        found = await self._ensure(monkeypatch, AttributeError("x"))

        for answer in found.values():
            assert answer["established"] is False
            assert "AttributeError" in " ".join(answer["notes"])

    async def test_the_note_carries_the_type_and_not_the_message(self, monkeypatch):
        """An exception message can quote a row back, and this one is stored on
        the case and rendered on a screen."""
        found = await self._ensure(monkeypatch, ValueError("Supplier 13 claims SAR 399.53"))

        written = " ".join(answer["notes"][0] for answer in found.values())
        assert "ValueError" in written
        assert "Supplier 13" not in written
        assert "399.53" not in written

    async def test_the_defect_is_in_the_log_with_its_trace(self, monkeypatch, caplog):
        """Guarded is not swallowed. Anything reaching here is something to fix,
        so the whole trace is logged even though nothing is raised."""
        with caplog.at_level(logging.ERROR, logger="app.investigation.basis_service"):
            await self._ensure(monkeypatch, AttributeError("x"))

        assert any("basis_ensure_failed" in record.message for record in caplog.records)
        assert any(record.exc_info for record in caplog.records)

    def test_the_promise_is_the_modules_own_words(self):
        """So the guard is read against what it was written for, and a future
        edit that drops one has to drop the other."""
        import inspect

        from app.investigation import basis_service

        assert "Nothing here raises" in (inspect.getdoc(basis_service) or "")
        assert "does not raise" in (inspect.getdoc(basis_service.ensure) or "")
