"""Logical model roles.

Application code names a *role*, never a model. Which model sits behind a role
is decided by configuration, so a role can be repointed at a different HUMAIN
deployment without touching agents, RAG or workflows.
"""

from enum import StrEnum


class ModelRole(StrEnum):
    """Workloads that may each be served by a different model."""

    AUDIT_REASONING = "AUDIT_REASONING_MODEL"
    DOCUMENT_ANALYSIS = "DOCUMENT_ANALYSIS_MODEL"
    RAG_GENERATION = "RAG_GENERATION_MODEL"
    REPORT_GENERATION = "REPORT_GENERATION_MODEL"
    EMBEDDING = "EMBEDDING_MODEL"


#: Roles that produce text. EMBEDDING is handled by the embedding path instead.
GENERATION_ROLES: tuple[ModelRole, ...] = (
    ModelRole.AUDIT_REASONING,
    ModelRole.DOCUMENT_ANALYSIS,
    ModelRole.RAG_GENERATION,
    ModelRole.REPORT_GENERATION,
)
