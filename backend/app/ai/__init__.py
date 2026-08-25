"""AI and RAG layer for VAT audits.

Everything here is model-agnostic. Agents name a logical role and declare the
capabilities they need; :class:`~app.llm.service.LLMService` resolves that to
whatever model configuration points at - HUMAIN in production, another provider
during development - without this package changing.

    agents   VAT audit agents (document analysis, investigation, reporting)
    prompts  versioned prompt templates
    rag      regulatory retrieval-augmented generation
"""

from .agents import (
    Agent,
    AgentSpec,
    AuditReportAgent,
    DocumentAnalysisAgent,
    FlagHypothesisAgent,
    VatInvestigationAgent,
)
from .rag import (
    Document,
    EmbeddingBinding,
    EmbeddingConfigurationChanged,
    InMemoryVectorStore,
    RagAnswer,
    RagPipeline,
    RegulatoryRagAgent,
    RetrievedChunk,
    VectorStore,
    chunk_text,
)

__all__ = [
    "Agent",
    "AgentSpec",
    "AuditReportAgent",
    "Document",
    "DocumentAnalysisAgent",
    "FlagHypothesisAgent",
    "EmbeddingBinding",
    "EmbeddingConfigurationChanged",
    "InMemoryVectorStore",
    "RagAnswer",
    "RagPipeline",
    "RegulatoryRagAgent",
    "RetrievedChunk",
    "VatInvestigationAgent",
    "VectorStore",
    "chunk_text",
]
