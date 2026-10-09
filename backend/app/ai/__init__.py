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
    (regulatory retrieval lives in app.rag, which owns the corpus, the
     article-aware chunking and the staged retrieval this package's tools call)

The first four are the shared substrate: each capability built on top of them -
investigation, conversation, drafting - reads the same snapshot, calls the same
tools, and is checked by the same guards, so their responsibilities stay separate
without their machinery being duplicated.
"""

from .agents import (
    AccountRoleAgent,
    Agent,
    AgentSpec,
    AskedForAgent,
    AuditReportAgent,
    CaseDraftAgent,
    DocumentAnalysisAgent,
    FlagHypothesisAgent,
    RuleBuilderAgent,
    SheetColumnsAgent,
    SheetKindAgent,
    TaxpayerReplyAgent,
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
from .regulation import NullRegulationSource, RegulationHit, RegulationSource
from .tools import Capability as ToolCapability
from .tools import Tool, ToolCall, ToolContext, ToolError

__all__ = [
    "Agent",
    "AgentSpec",
    "AccountRoleAgent",
    "AskedForAgent",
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
    "RuleBuilderAgent",
    "SheetColumnsAgent",
    "SheetKindAgent",
    "TaxpayerReplyAgent",
    "Tool",
    "ToolCall",
    "ToolCapability",
    "ToolContext",
    "ToolError",
    "Unit",
    "AuditReportAgent",
    "CaseDraftAgent",
    "DocumentAnalysisAgent",
    "FlagHypothesisAgent",
    "EmbeddingBinding",
    "VatInvestigationAgent",
]
