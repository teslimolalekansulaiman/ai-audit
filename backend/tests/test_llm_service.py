"""LLMService behaviour: capability enforcement, fallback, tracing, redaction."""

import pytest

from app.llm import (
    Capability,
    InMemoryTraceSink,
    LLMRequestError,
    LLMService,
    LLMSettings,
    ModelRole,
    UnsupportedCapabilityError,
    requires,
    user,
)
from app.llm.adapters.base import LLMAdapter
from app.llm.adapters.echo import EchoAdapter
from app.llm.types import CallContext, CompletionResult, EmbeddingResult, TokenUsage


def service(sink: InMemoryTraceSink | None = None, adapter=None, **settings_kwargs) -> LLMService:
    base = {
        "llm_target": "echo",
        "llm_default_model": "test-model",
        "llm_capabilities": "json_output,temperature",
    }
    return LLMService(
        LLMSettings(**{**base, **settings_kwargs}),
        adapter=adapter or EchoAdapter(),
        trace_sink=sink or InMemoryTraceSink(),
    )


class FlakyAdapter(LLMAdapter):
    """Fails for one named model, succeeds for anything else."""

    name = "flaky"

    def __init__(self, failing_model: str) -> None:
        self.failing_model = failing_model
        self.seen: list[str] = []

    async def complete(self, request):
        self.seen.append(request.model)
        if request.model == self.failing_model:
            raise LLMRequestError("simulated upstream failure")
        return CompletionResult(text="ok", model=request.model, usage=TokenUsage(3, 2))

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0, 0.0),), model=request.model)


class TestCapabilityEnforcement:
    async def test_declared_requirement_missing_fails_explicitly(self):
        with pytest.raises(UnsupportedCapabilityError) as error:
            await service().complete(
                role=ModelRole.DOCUMENT_ANALYSIS,
                messages=[user("hi")],
                requires=requires(Capability.VISION),
            )
        message = str(error.value)
        assert "vision" in message and "test-model" in message and "LLM_CAPABILITIES" in message

    async def test_tools_imply_tool_calling(self):
        """Asking for tools against a model that has none must not silently drop them."""
        with pytest.raises(UnsupportedCapabilityError, match="tool_calling"):
            await service().complete(
                role=ModelRole.AUDIT_REASONING,
                messages=[user("hi")],
                tools=({"type": "function", "function": {"name": "lookup"}},),
            )

    async def test_json_output_implies_json_capability(self):
        # A real platform declares nothing until the operator says so, so an
        # undeclared model must refuse rather than assume.
        undeclared = service(
            llm_target="openai_compatible", llm_capabilities="", llm_default_model="test-model"
        )
        with pytest.raises(UnsupportedCapabilityError, match="json_output"):
            await undeclared.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")], json_output=True)

    async def test_echo_target_declares_what_it_emulates(self, monkeypatch):
        """The offline stand-in ships usable defaults; a real platform does not."""
        # conftest declares capabilities for the suite; this is about the default.
        monkeypatch.delenv("LLM_CAPABILITIES", raising=False)
        spec = LLMSettings(llm_target="echo", llm_capabilities="").resolve_model(ModelRole.AUDIT_REASONING)
        assert Capability.JSON_OUTPUT in spec.capabilities
        assert Capability.EMBEDDINGS in spec.capabilities
        # Still not everything: what echo cannot do must keep failing loudly.
        assert Capability.TOOL_CALLING not in spec.capabilities
        assert Capability.VISION not in spec.capabilities

    async def test_declared_capabilities_override_the_echo_default(self):
        spec = LLMSettings(llm_target="echo", llm_capabilities="vision").resolve_model(
            ModelRole.AUDIT_REASONING
        )
        assert spec.capabilities == frozenset({Capability.VISION})

    async def test_context_window_shortfall_fails(self):
        with pytest.raises(UnsupportedCapabilityError, match="context window"):
            await service(llm_context_window=8000).complete(
                role=ModelRole.AUDIT_REASONING,
                messages=[user("hi")],
                requires=requires(min_context_window=128000),
            )

    async def test_unknown_context_window_fails_when_a_minimum_is_required(self):
        with pytest.raises(UnsupportedCapabilityError, match="unknown"):
            await service().complete(
                role=ModelRole.AUDIT_REASONING,
                messages=[user("hi")],
                requires=requires(min_context_window=1000),
            )

    async def test_satisfied_requirements_pass(self):
        result = await service(llm_context_window=200000).complete(
            role=ModelRole.AUDIT_REASONING,
            messages=[user("hi")],
            requires=requires(Capability.JSON_OUTPUT, min_context_window=100000),
            json_output=True,
        )
        assert result.text


class TestTemperatureHandling:
    async def test_explicitly_requested_temperature_is_a_hard_requirement(self):
        with pytest.raises(UnsupportedCapabilityError, match="temperature"):
            await service(llm_capabilities="json_output").complete(
                role=ModelRole.AUDIT_REASONING, messages=[user("hi")], temperature=0.2
            )

    async def test_configured_default_temperature_is_dropped_and_traced(self):
        """Not silent: the omission is recorded in the audit trail."""
        sink = InMemoryTraceSink()
        await service(sink, llm_capabilities="json_output", llm_temperature=0.7).complete(
            role=ModelRole.AUDIT_REASONING, messages=[user("hi")]
        )
        assert sink.traces[0].omitted_parameters == ("temperature",)


class TestFallback:
    async def test_falls_back_and_records_it(self):
        sink = InMemoryTraceSink()
        adapter = FlakyAdapter(failing_model="primary")
        svc = service(sink, adapter=adapter, llm_default_model="primary", llm_fallback_model="secondary")

        result = await svc.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])

        assert result.model == "secondary"
        assert adapter.seen == ["primary", "secondary"]
        assert sink.traces[0].fallback_used is True

    async def test_without_a_fallback_the_error_propagates(self):
        svc = service(adapter=FlakyAdapter(failing_model="primary"), llm_default_model="primary")
        with pytest.raises(LLMRequestError):
            await svc.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])

    async def test_failures_are_traced(self):
        sink = InMemoryTraceSink()
        svc = service(sink, adapter=FlakyAdapter(failing_model="primary"), llm_default_model="primary")
        with pytest.raises(LLMRequestError):
            await svc.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])
        assert "LLMRequestError" in (sink.traces[0].error or "")


class TestTraceability:
    async def test_trace_carries_the_audit_provenance(self):
        sink = InMemoryTraceSink()
        await service(sink).complete(
            role=ModelRole.AUDIT_REASONING,
            messages=[user("assess this")],
            context=CallContext(
                agent="vat_investigation",
                case_id="VAT-2026-00001",
                prompt_version="1.0.0",
                retrieval_sources=("VAT Implementing Regulation Art. 47",),
            ),
        )
        trace = sink.traces[0]
        assert trace.role == "AUDIT_REASONING_MODEL"
        assert trace.target == "echo"
        assert trace.adapter == "echo"
        assert trace.model == "test-model"
        assert trace.agent == "vat_investigation"
        assert trace.case_id == "VAT-2026-00001"
        assert trace.prompt_version == "1.0.0"
        assert trace.retrieval_sources == ("VAT Implementing Regulation Art. 47",)
        assert trace.latency_ms >= 0
        assert trace.timestamp
        assert trace.total_tokens == (trace.input_tokens or 0) + (trace.output_tokens or 0)

    async def test_trace_excludes_secrets_and_prompt_bodies(self):
        sink = InMemoryTraceSink()
        svc = LLMService(
            LLMSettings(
                llm_target="humain",
                humain_base_url="https://humain.example/v1",
                humain_api_key="super-secret-key",
                humain_model="humain-1",
                llm_capabilities="json_output",
            ),
            adapter=EchoAdapter(),
            trace_sink=sink,
        )
        await svc.complete(
            role=ModelRole.AUDIT_REASONING,
            messages=[user("taxpayer 3001472589 declared SAR 4,200,000")],
        )
        emitted = str(sink.traces[0].as_dict())
        assert "super-secret-key" not in emitted
        assert "3001472589" not in emitted
        assert "taxpayer" not in emitted.lower()

    async def test_embeddings_are_traced_too(self):
        sink = InMemoryTraceSink()
        await service(sink).embed(texts=["alpha", "beta"])
        assert sink.traces[0].role == "EMBEDDING_MODEL"
