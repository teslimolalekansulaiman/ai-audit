"""Agents and RAG stay portable across model configuration changes."""

import pytest

from app.ai import (
    AuditReportAgent,
    Document,
    DocumentAnalysisAgent,
    EmbeddingConfigurationChanged,
    InMemoryVectorStore,
    RagPipeline,
    RegulatoryRagAgent,
    VatInvestigationAgent,
    chunk_text,
)
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ModelRole, UnsupportedCapabilityError
from app.llm.adapters.echo import EchoAdapter

CAPABILITIES = "json_output,document_understanding,temperature"

CORPUS = [
    Document(
        id="vat-reg-47",
        text="Input tax may not be deducted on entertainment expenses incurred by the taxable person.",
        source="VAT Implementing Regulation Art. 47",
    ),
    Document(
        id="vat-reg-33",
        text=(
            "Export of goods outside the Council Territory is zero-rated where "
            "evidence of export is retained."
        ),
        source="VAT Implementing Regulation Art. 33",
    ),
]


def service(sink=None, **overrides) -> LLMService:
    base = {"llm_target": "echo", "llm_default_model": "base-model", "llm_capabilities": CAPABILITIES}
    return LLMService(
        LLMSettings(**{**base, **overrides}), adapter=EchoAdapter(), trace_sink=sink or InMemoryTraceSink()
    )


class TestChunking:
    def test_splits_with_overlap(self):
        chunks = chunk_text("word " * 400, size=200, overlap=50)
        assert len(chunks) > 1
        assert all(len(chunk) <= 200 for chunk in chunks)

    def test_short_text_is_one_chunk(self):
        assert chunk_text("a short clause") == ["a short clause"]

    def test_empty_text_yields_nothing(self):
        assert chunk_text("   ") == []

    def test_rejects_overlap_at_or_above_size(self):
        with pytest.raises(ValueError, match="overlap"):
            chunk_text("text", size=100, overlap=100)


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


class TestRagPortability:
    async def test_ingest_retrieve_and_generate(self):
        llm = service()
        pipeline = RagPipeline(llm, InMemoryVectorStore())

        assert await pipeline.ingest(CORPUS) == 2
        retrieved = await pipeline.retrieve("entertainment expenses deduction", limit=2)
        assert retrieved and all(0.0 <= item.score <= 1.0001 for item in retrieved)

        answer = await pipeline.generate("Can input tax be deducted on entertainment?", limit=2)
        assert answer.text
        assert answer.sources

    async def test_generation_model_changes_without_touching_the_corpus(self):
        """Requirement: changing RAG_GENERATION_MODEL must not rebuild the knowledge base."""
        store = InMemoryVectorStore()
        await RagPipeline(service(), store).ingest(CORPUS)
        chunk_count = len(store)

        sink = InMemoryTraceSink()
        repointed = RagPipeline(service(sink, llm_role_rag_generation_model="humain-rag-v2"), store)
        answer = await repointed.generate("zero-rated exports?", limit=2)

        assert answer.text
        assert len(store) == chunk_count, "the corpus must survive a generation-model change"
        generation = [t for t in sink.traces if t.role == ModelRole.RAG_GENERATION.value]
        assert generation[0].model == "humain-rag-v2"

    async def test_changing_the_embedding_model_fails_loudly(self):
        """The dependency is explicit: stored vectors are meaningless under a new model."""
        store = InMemoryVectorStore()
        await RagPipeline(service(llm_embedding_model="embed-v1"), store).ingest(CORPUS)

        repointed = RagPipeline(service(llm_embedding_model="embed-v2"), store)
        with pytest.raises(EmbeddingConfigurationChanged) as error:
            await repointed.retrieve("anything")

        message = str(error.value)
        assert "embed-v1" in message and "embed-v2" in message
        assert "re-ingest" in message
        assert "RAG_GENERATION_MODEL alone does not require this" in message

    async def test_embedding_and_generation_roles_are_independent(self):
        sink = InMemoryTraceSink()
        llm = service(sink, llm_embedding_model="humain-embed", llm_role_rag_generation_model="humain-writer")
        pipeline = RagPipeline(llm, InMemoryVectorStore())
        await pipeline.ingest(CORPUS)
        await pipeline.generate("exports", limit=1)

        by_role = {t.role: t.model for t in sink.traces}
        assert by_role[ModelRole.EMBEDDING.value] == "humain-embed"
        assert by_role[ModelRole.RAG_GENERATION.value] == "humain-writer"

    async def test_retrieval_sources_reach_the_audit_trail(self):
        sink = InMemoryTraceSink()
        pipeline = RagPipeline(service(sink), InMemoryVectorStore())
        await pipeline.ingest(CORPUS)
        answer = await RegulatoryRagAgent(pipeline).run(question="exports", case_id="VAT-2026-00003")

        generation = [t for t in sink.traces if t.role == ModelRole.RAG_GENERATION.value][0]
        assert generation.retrieval_sources == answer.sources
        assert generation.case_id == "VAT-2026-00003"
        assert all(source.startswith("VAT Implementing Regulation") for source in answer.sources)

    async def test_empty_corpus_ingest_is_a_no_op(self):
        pipeline = RagPipeline(service(), InMemoryVectorStore())
        assert await pipeline.ingest([Document(id="d", text="  ", source="s")]) == 0
