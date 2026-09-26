"""A truncated answer is asked for again, with room to answer in.

This is the fault that took a deployment down for an afternoon. On a reasoning
model the thinking is spent from the same budget as the reply, so a ceiling
generous for a paragraph can be consumed entirely before a visible token is
written. The call succeeds - HTTP 200, no error, tokens billed - and returns an
empty string, which every agent asking for JSON reports as a model that would
not answer in the shape it was asked for. Measured on one deployment: 41 calls,
22% of the corpus sweep, 26% of flag hypotheses, and an error count of zero.

Every caller handled it the same way, which was badly: by reporting a
configuration problem none of them could see. So it is handled once, here,
where the finish reason is already in hand.

One retry at twice the budget. Not a permanently higher ceiling, because the
room is only wanted by the calls that ran out and paying for it on every call
is how the ceiling came to be lowered; and not two retries, because a call that
ran out twice at twice the budget has a prompt that does not fit rather than a
budget that is tight.
"""

import pytest

from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ModelRole, user
from app.llm.adapters.base import LLMAdapter
from app.llm.service import TRUNCATION_HEADROOM, TRUNCATION_RETRIES
from app.llm.types import CallContext, CompletionResult, EmbeddingResult, TokenUsage

pytestmark = pytest.mark.anyio


class RunsOut(LLMAdapter):
    """Truncates until it is given enough room, then answers."""

    name = "runs-out"

    def __init__(self, needs: int) -> None:
        self.needs, self.budgets = needs, []

    async def complete(self, request):
        self.budgets.append(request.max_output_tokens)
        if (request.max_output_tokens or 0) < self.needs:
            # What the gateway actually returns: success, and nothing in it.
            return CompletionResult(
                text="",
                model=request.model,
                usage=TokenUsage(100, request.max_output_tokens or 0),
                finish_reason="length",
            )
        return CompletionResult(
            text='{"ok": true}', model=request.model, usage=TokenUsage(100, 12), finish_reason="stop"
        )

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0,),), model=request.model)


def service(adapter, sink, *, budget: int | None = 3000):
    return LLMService(
        LLMSettings(
            llm_target="echo",
            llm_default_model="test-model",
            llm_capabilities="json_output",
            llm_max_output_tokens=budget,
        ),
        adapter=adapter,
        trace_sink=sink,
    )


async def call(adapter, sink, **kwargs):
    return await service(adapter, sink, **kwargs).complete(
        role=ModelRole.AUDIT_REASONING,
        messages=[user("explain this flag")],
        json_output=True,
        context=CallContext(agent="flag_hypothesis", case_id="VAT-2026-00001"),
    )


class TestItAsksAgainWithRoom:
    async def test_an_empty_truncated_answer_is_retried(self):
        adapter, sink = RunsOut(needs=6000), InMemoryTraceSink()
        result = await call(adapter, sink)
        assert result.text == '{"ok": true}', "the answer that was there all along"
        assert adapter.budgets == [3000, 6000]

    async def test_the_budget_is_doubled(self):
        adapter, sink = RunsOut(needs=6000), InMemoryTraceSink()
        await call(adapter, sink)
        assert adapter.budgets[1] == adapter.budgets[0] * TRUNCATION_HEADROOM

    async def test_a_truncated_partial_answer_is_retried_too(self):
        """Cut off mid-object is as unusable as cut off before starting."""

        class Partial(RunsOut):
            async def complete(self, request):
                self.budgets.append(request.max_output_tokens)
                if len(self.budgets) == 1:
                    return CompletionResult(
                        text='{"hypotheses": [{"expl',
                        model=request.model,
                        usage=TokenUsage(100, 3000),
                        finish_reason="length",
                    )
                return CompletionResult(
                    text="{}", model=request.model, usage=TokenUsage(100, 9), finish_reason="stop"
                )

        adapter, sink = Partial(needs=0), InMemoryTraceSink()
        assert (await call(adapter, sink)).text == "{}"
        assert len(adapter.budgets) == 2

    @pytest.mark.parametrize("spelling", ["length", "max_tokens", "LENGTH"])
    async def test_every_spelling_a_provider_uses(self, spelling):
        class Says(RunsOut):
            async def complete(self, request):
                self.budgets.append(request.max_output_tokens)
                if len(self.budgets) == 1:
                    return CompletionResult(
                        text="", model=request.model, usage=TokenUsage(1, 1), finish_reason=spelling
                    )
                return CompletionResult(
                    text="{}", model=request.model, usage=TokenUsage(1, 1), finish_reason="stop"
                )

        adapter = Says(needs=0)
        await call(adapter, InMemoryTraceSink())
        assert len(adapter.budgets) == 2, f"{spelling} must be read as running out of room"


class TestItStops:
    async def test_it_does_not_retry_forever(self):
        """Twice the budget and still truncated is a prompt that does not fit."""
        adapter, sink = RunsOut(needs=10**9), InMemoryTraceSink()
        result = await call(adapter, sink)
        assert result.text == ""
        assert len(adapter.budgets) == 1 + TRUNCATION_RETRIES

    async def test_an_answer_that_finished_is_not_retried(self):
        adapter, sink = RunsOut(needs=0), InMemoryTraceSink()
        await call(adapter, sink)
        assert len(adapter.budgets) == 1

    async def test_no_budget_means_nothing_to_double(self):
        """An unset ceiling has no number to raise, and 2 * None is not a plan."""
        adapter, sink = RunsOut(needs=10**9), InMemoryTraceSink()
        await call(adapter, sink, budget=None)
        assert len(adapter.budgets) == 1


class TestBothAttemptsAreOnTheRecord:
    async def test_the_truncated_attempt_is_traced(self):
        """It was billed for, so it is not quietly dropped - and /llm/usage
        keeps showing truncation even once the retry hides it from the user."""
        adapter, sink = RunsOut(needs=6000), InMemoryTraceSink()
        await call(adapter, sink)
        assert len(sink.traces) == 2
        assert sink.traces[0].finish_reason == "length"
        assert sink.traces[0].response_chars == 0
        assert sink.traces[1].finish_reason == "stop"
