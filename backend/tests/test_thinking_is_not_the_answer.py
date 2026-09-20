"""Directing a reasoning model's thinking, separately from its answer's length.

``LLM_MAX_OUTPUT_TOKENS`` was two settings wearing one name. On a reasoning
model the thinking is spent from the same budget as the reply, so a ceiling
generous for a paragraph can be gone before a visible token is written - HTTP
200, a finish reason of "length", an empty string, and every agent asking for
JSON reporting a model that did not answer in the shape it was asked for. The
only lever was to raise the ceiling, which buys the room by paying for it in
latency, which is the thing the ceiling had just been lowered to fix.

``Capability.REASONING_CONTROLS`` was already in the enum and wired to nothing.
This is that capability doing the job it was named for.

The gate matters as much as the feature. The adapter sets ``drop_params =
False`` on purpose, so an unsupported parameter is a failed call rather than an
ignored one - which means a configured effort left set while the model is
swapped underneath it would take every agent down at once. So the same rule
temperature already follows: a configured default is dropped and the omission
traced, an explicitly requested one is a hard requirement and fails loudly.
"""

import pytest

from app.llm import (
    Capability,
    InMemoryTraceSink,
    LLMService,
    LLMSettings,
    ModelRole,
    UnsupportedCapabilityError,
    requires,
    user,
)
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult, TokenUsage

pytestmark = pytest.mark.anyio


class Recording(LLMAdapter):
    """Keeps the request, so what reached the provider can be asserted."""

    name = "recording"

    def __init__(self) -> None:
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        return CompletionResult(text="{}", model=request.model, usage=TokenUsage(1, 1))

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0,),), model=request.model)


def service(adapter, sink, *, capabilities: str, effort: str = ""):
    return LLMService(
        LLMSettings(
            llm_target="echo",
            llm_default_model="test-model",
            llm_capabilities=capabilities,
            llm_reasoning_effort=effort,
        ),
        adapter=adapter,
        trace_sink=sink,
    )


async def run(svc, **kwargs):
    return await svc.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")], **kwargs)


WITH = "json_output,reasoning_controls"
WITHOUT = "json_output"


class TestItReachesTheModel:
    async def test_a_configured_effort_is_sent(self):
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITH, effort="low"))
        assert adapter.requests[-1].reasoning_effort == "low"

    async def test_a_call_may_ask_for_its_own(self):
        """A one-line classification and a whole-case assessment are not the
        same amount of thinking, and the role they share cannot say so."""
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITH, effort="low"), reasoning_effort="high")
        assert adapter.requests[-1].reasoning_effort == "high"

    async def test_unset_sends_nothing(self):
        """Absent, not a default this codebase invented on the model's behalf."""
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITH))
        assert adapter.requests[-1].reasoning_effort is None

    async def test_a_blank_setting_is_absence_and_not_an_empty_value(self):
        """Copying .env.example unedited must not send reasoning_effort=""."""
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITH, effort=""))
        assert adapter.requests[-1].reasoning_effort is None


class TestTheGate:
    """drop_params is False, so an unsupported parameter fails the call."""

    async def test_a_configured_effort_is_dropped_for_a_model_that_cannot_take_it(self):
        """Dropped rather than sent: otherwise one stale variable takes every
        agent down the moment the model is swapped underneath it."""
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITHOUT, effort="low"))
        assert adapter.requests[-1].reasoning_effort is None

    async def test_the_drop_is_on_the_record(self):
        adapter, sink = Recording(), InMemoryTraceSink()
        await run(service(adapter, sink, capabilities=WITHOUT, effort="low"))
        assert "reasoning_effort" in sink.traces[-1].omitted_parameters

    async def test_an_explicitly_requested_effort_refuses_instead(self):
        """A caller that asked for it is not served something else quietly."""
        adapter, sink = Recording(), InMemoryTraceSink()
        with pytest.raises(UnsupportedCapabilityError, match="reasoning_controls"):
            await run(service(adapter, sink, capabilities=WITHOUT), reasoning_effort="low")

    async def test_an_agent_may_declare_the_requirement(self):
        adapter, sink = Recording(), InMemoryTraceSink()
        with pytest.raises(UnsupportedCapabilityError, match="reasoning_controls"):
            await run(
                service(adapter, sink, capabilities=WITHOUT),
                requires=requires(Capability.REASONING_CONTROLS),
            )


class TestTheConfiguration:
    def test_the_capability_name_is_accepted(self):
        from app.llm.capabilities import parse_capabilities

        assert Capability.REASONING_CONTROLS in parse_capabilities(WITH)

    def test_the_spec_reports_it(self):
        spec = LLMSettings(
            llm_target="echo",
            llm_default_model="m",
            llm_capabilities=WITH,
            llm_reasoning_effort="low",
        ).resolve_model(ModelRole.AUDIT_REASONING)
        assert spec.reasoning_effort == "low"
        assert spec.describe()["reasoning_effort"] == "low"

    def test_any_value_the_platform_accepts_passes_through(self):
        """No closed list here: one would reject a valid value the day a
        provider adds it, and an unusable one fails at the first call."""
        spec = LLMSettings(
            llm_target="echo",
            llm_default_model="m",
            llm_capabilities=WITH,
            llm_reasoning_effort="minimal",
        ).resolve_model(ModelRole.AUDIT_REASONING)
        assert spec.reasoning_effort == "minimal"
