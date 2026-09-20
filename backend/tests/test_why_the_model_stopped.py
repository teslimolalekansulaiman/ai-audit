"""Four faults arrived as one sentence, and two of them are fixed backwards.

An agent that asks for JSON and gets something else reports "the model did not
return a JSON object". :func:`app.ai.parsing.parse_object` returns ``None`` for
prose, for a JSON array, for a truncated object, and for the empty string, and
the caller cannot tell which it had. Two of those four are a model answering in
the wrong shape - change the configuration. The other two are a model that never
got to answer, because the budget ran out; against a reasoning model the
thinking is spent from the same budget, so the call returns HTTP 200, a finish
reason of "length", and an empty string. That is fixed by *raising* the budget,
and every hour spent changing the model instead is an hour spent making it
worse.

Every adapter already reported ``finish_reason`` into ``CompletionResult``.
Nothing read it, nothing stored it, and so no failure that had already happened
could be diagnosed afterwards - only reproduced. These tests hold it to the
table and to the endpoint the question is actually asked of.

Both columns are metadata: a reason from the provider's fixed set, and a count
of characters. No model output is stored, which is the guarantee the table
already makes about prompts and taxpayer figures.
"""

import pytest

from app.llm import LLMService, LLMSettings, ModelRole, user
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CallContext, CompletionResult, EmbeddingResult, TokenUsage

pytestmark = pytest.mark.anyio


class Stopping(LLMAdapter):
    """A model that stops for a stated reason, having written what it wrote."""

    name = "stopping"

    def __init__(self, text: str, finish_reason: str | None) -> None:
        self.text, self.finish_reason = text, finish_reason

    async def complete(self, request):
        return CompletionResult(
            text=self.text,
            model=request.model,
            usage=TokenUsage(120, 3000),
            finish_reason=self.finish_reason,
        )

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0, 0.0),), model=request.model)


def service(adapter, sink):
    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="test-model", llm_capabilities="json_output"),
        adapter=adapter,
        trace_sink=sink,
    )


async def call(adapter, sink):
    await service(adapter, sink).complete(
        role=ModelRole.AUDIT_REASONING,
        messages=[user("explain this flag")],
        context=CallContext(agent="investigator", case_id="VAT-2026-00001"),
    )
    return sink.traces[-1]


class TestTheReasonIsKept:
    async def test_a_budget_that_ran_out_says_so(self, sink):
        """The failure this exists for: billed for 3000 tokens, nothing written."""
        trace = await call(Stopping("", "length"), sink)
        assert trace.finish_reason == "length"
        assert trace.response_chars == 0
        assert trace.error is None, "the call did not fail - that is the whole problem"

    async def test_a_model_answering_in_prose_is_a_different_record(self, sink):
        """Same symptom at the agent, opposite fix."""
        trace = await call(Stopping("Here is what I think about this flag.", "stop"), sink)
        assert trace.finish_reason == "stop"
        assert trace.response_chars > 0

    async def test_a_truncated_object_is_distinguishable_from_an_absent_one(self, sink):
        """Both unparseable; one wrote most of an answer and one wrote none."""
        cut = await call(Stopping('{"hypotheses": [{"explanation": "the regis', "length"), sink)
        nothing = await call(Stopping("", "length"), sink)
        assert cut.finish_reason == nothing.finish_reason == "length"
        assert cut.response_chars > 0 and nothing.response_chars == 0

    async def test_a_provider_that_reports_nothing_records_nothing(self):
        """Absent, not "stop". Inventing one would make every historical
        failure look like a model that chose to answer that way."""
        from app.llm import InMemoryTraceSink

        sink = InMemoryTraceSink()
        trace = await call(Stopping("{}", None), sink)
        assert trace.finish_reason is None


class TestTheTraceStillCarriesNoContent:
    """A count of characters is not the characters."""

    async def test_the_answer_itself_is_not_stored(self, sink):
        secret = '{"taxpayer": "3001234567890003", "vat": "171508.68"}'
        trace = await call(Stopping(secret, "stop"), sink)
        assert trace.response_chars == len(secret)
        assert "3001234567890003" not in str(trace.as_dict())
        assert "171508.68" not in str(trace.as_dict())


class TestItReachesTheTable:
    async def test_both_columns_persist(self, session):
        from sqlalchemy import select

        from app.models import LLMTraceRecord
        from app.observability import DatabaseTraceSink

        db = DatabaseTraceSink()
        await call(Stopping("", "length"), _Fan(db))
        stored = (await session.execute(select(LLMTraceRecord))).scalars().all()
        assert len(stored) == 1
        assert stored[0].finish_reason == "length"
        assert stored[0].response_chars == 0


class _Fan:
    """A sink that records to the database and keeps the trace to assert on."""

    def __init__(self, inner) -> None:
        self.inner, self.traces = inner, []

    async def record(self, trace):
        self.traces.append(trace)
        await self.inner.record(trace)


@pytest.fixture
def sink():
    from app.llm import InMemoryTraceSink

    return InMemoryTraceSink()
