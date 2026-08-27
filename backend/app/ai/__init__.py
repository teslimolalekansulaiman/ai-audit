"""AI and RAG layer for VAT audits.

Everything here is model-agnostic. Agents name a logical role and declare the
capabilities they need; :class:`~app.llm.service.LLMService` resolves that to
whatever model configuration points at - HUMAIN in production, another provider
during development - without this package changing.

    context     the case as one snapshot, with every value referenced
    tools       deterministic computations a model may ask for
    guards      what is checked after generation rather than asked for
    regulation  the port a regulation corpus connects through
    agents      VAT audit agents (document analysis, investigation, reporting)
    prompts     versioned prompt templates
    rag         regulatory retrieval-augmented generation

The first four are the shared substrate: each capability built on top of them -
investigation, conversation, drafting - reads the same snapshot, calls the same
tools, and is checked by the same guards, so their responsibilities stay separate
without their machinery being duplicated.
"""

from .agents import (
    Agent,
    AgentSpec,
    AuditReportAgent,
    DocumentAnalysisAgent,
    FlagHypothesisAgent,
    VatInvestigationAgent,
)
from .context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    FindingFacts,
    Observation,
    RefKind,
    RequestFacts,
    RoundFacts,
    Unit,
)
from .guards import Breach, GuardKind, GuardReport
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
from .regulation import NullRegulationSource, RegulationHit, RegulationSource
from .tools import Capability as ToolCapability
from .tools import Tool, ToolCall, ToolContext, ToolError

__all__ = [
    "Agent",
    "AgentSpec",
    "Breach",
    "CaseContext",
    "CaseFacts",
    "DocumentFacts",
    "EvidenceRef",
    "FindingFacts",
    "GuardKind",
    "GuardReport",
    "NullRegulationSource",
    "Observation",
    "RefKind",
    "RegulationHit",
    "RegulationSource",
    "RequestFacts",
    "RoundFacts",
    "Tool",
    "ToolCall",
    "ToolCapability",
    "ToolContext",
    "ToolError",
    "Unit",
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
