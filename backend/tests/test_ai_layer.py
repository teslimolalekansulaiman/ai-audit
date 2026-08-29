"""Agents stay portable across model configuration changes.

Regulatory retrieval used to live in this package as a character-window RAG
over an in-memory store. It moved to :mod:`app.rag`, which chunks by article
rather than by token count and indexes into Postgres, and is exercised in
``test_rag_corpus.py``. What remained here is the property that made the old
module worth having: an agent names a role, and which model serves it is
configuration.
"""

import pytest

from app.ai import AuditReportAgent, DocumentAnalysisAgent, VatInvestigationAgent
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ModelRole, UnsupportedCapabilityError
from app.llm.adapters.echo import EchoAdapter

CAPABILITIES = "json_output,document_understanding,temperature"


def service(sink=None, **overrides) -> LLMService:
    base = {"llm_target": "echo", "llm_default_model": "base-model", "llm_capabilities": CAPABILITIES}
    return LLMService(
        LLMSettings(**{**base, **overrides}), adapter=EchoAdapter(), trace_sink=sink or InMemoryTraceSink()
    )


class TestAgents:
    async def test_each_agent_uses_its_own_role(self):
        sink = InMemoryTraceSink()
        llm = service(sink)

        await DocumentAnalysisAgent(llm).run(case_id="VAT-2026-00001", document_text="invoice")
        await VatInvestigationAgent(llm).run(
            case_id="VAT-2026-00001",
            creation_reason="refund pattern",
            tax_period="2025",
            activities="46",
            findings="none",
        )
        await AuditReportAgent(llm).run(
            case_id="VAT-2026-00001",
            taxpayer_name="Example Co.",
            tax_period="2025",
            findings="none",
            assessment="none",
        )

        assert [t.role for t in sink.traces] == [
            ModelRole.DOCUMENT_ANALYSIS.value,
            ModelRole.AUDIT_REASONING.value,
            ModelRole.REPORT_GENERATION.value,
        ]

    async def test_agent_tags_traces_with_its_name_and_prompt_version(self):
        sink = InMemoryTraceSink()
        await DocumentAnalysisAgent(service(sink)).run(case_id="VAT-2026-00007", document_text="x")
        trace = sink.traces[0]
        assert (trace.agent, trace.case_id, trace.prompt_version) == (
            "document_analysis",
            "VAT-2026-00007",
            "1.0.0",
        )

    async def test_agent_declared_capability_is_enforced(self):
        """DocumentAnalysisAgent needs document understanding; a model without it fails."""
        llm = service(llm_capabilities="json_output")
        with pytest.raises(UnsupportedCapabilityError, match="document_understanding"):
            await DocumentAnalysisAgent(llm).run(case_id="VAT-2026-00001", document_text="x")

    async def test_agents_are_unchanged_when_roles_are_split_across_models(self):
        """Same agent classes, different models behind them - configuration only."""
        sink = InMemoryTraceSink()
        llm = service(
            sink,
            llm_role_document_analysis_model="humain-vision",
            llm_role_audit_reasoning_model="humain-reasoning",
        )
        await DocumentAnalysisAgent(llm).run(case_id="c", document_text="x")
        await VatInvestigationAgent(llm).run(
            case_id="c", creation_reason="r", tax_period="p", activities="46", findings="f"
        )
        assert [t.model for t in sink.traces] == ["humain-vision", "humain-reasoning"]


class TestEmbeddingIsConfiguredSeparately:
    """The corpus is bound to its embedding model; generation is not.

    Repointing the reasoning model must not invalidate an index that took
    minutes to build, and repointing the embedding model must not be allowed to
    happen quietly - the stored vectors stop meaning anything under a different
    model, and nothing raises when they are compared anyway.
    """

    async def test_the_two_roles_resolve_independently(self):
        llm = service(llm_embedding_model="humain-embed", llm_role_rag_generation_model="humain-writer")
        assert llm.model_for(ModelRole.EMBEDDING).model == "humain-embed"
        assert llm.model_for(ModelRole.RAG_GENERATION).model == "humain-writer"

    async def test_embeddings_can_be_served_by_another_platform(self):
        """Retrieval quality rests on the embedding model; reasoning does not."""
        settings = LLMSettings(
            llm_target="echo",
            llm_default_model="base-model",
            llm_capabilities=CAPABILITIES,
            embedding_target="echo",
        )
        assert settings.resolved_embedding_target.value == "echo"
        assert settings.embedding_endpoint().base_url is None

    def test_the_offline_stand_in_declares_that_its_vectors_are_not_semantic(self):
        offline = LLMSettings(llm_target="echo", llm_default_model="m")
        assert offline.embeddings_are_representative is False
        hosted = LLMSettings(
            llm_target="openai_compatible",
            openai_compatible_base_url="https://host.example/v1",
            llm_default_model="m",
        )
        assert hosted.embeddings_are_representative is True
