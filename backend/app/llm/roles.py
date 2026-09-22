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
    #: Inventing sample material for an auditor to edit - a fictitious taxpayer
    #: on the new-case form, and anything else the platform makes up rather
    #: than reads.
    #:
    #: Its own role because it is the only workload here that touches no
    #: taxpayer and produces nothing anybody relies on: every field it returns
    #: arrives in a form, editable, before a case exists. The other four reason
    #: about an audit, comprehend a document, answer from retrieved law or
    #: draft prose an auditor signs, and all four are worth a capable model.
    #: This one is worth the cheapest thing that returns JSON, and saying so in
    #: the role rather than in a comment is what lets a deployment act on it.
    #:
    #: It was AUDIT_REASONING, which cost a form-fill twenty-nine seconds of a
    #: reasoning model thinking about a company that does not exist, and then
    #: briefly DOCUMENT_ANALYSIS, which was nearer but still untrue - drafting
    #: is not comprehension, and a deployment putting a long-context reader on
    #: that role would have been paying for context this never uses.
    SAMPLE_DRAFTING = "SAMPLE_DRAFTING_MODEL"
    EMBEDDING = "EMBEDDING_MODEL"


#: Roles that produce text. EMBEDDING is handled by the embedding path instead.
GENERATION_ROLES: tuple[ModelRole, ...] = (
    ModelRole.AUDIT_REASONING,
    ModelRole.DOCUMENT_ANALYSIS,
    ModelRole.RAG_GENERATION,
    ModelRole.REPORT_GENERATION,
    ModelRole.SAMPLE_DRAFTING,
)
