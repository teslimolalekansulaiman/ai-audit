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
    #: Applying criteria somebody else wrote to many short pieces of text.
    #:
    #: The register lines of a purchase book against a provision's own test,
    #: forty at a time, with the amounts stripped out before they are sent. The
    #: model returns labels; every figure that follows is summed in Python from
    #: the rows it named, so a wrong label is visible as a wrong population and
    #: not as a wrong number.
    #:
    #: Separate from DOCUMENT_ANALYSIS, which it superficially resembles. That
    #: role reads whole documents - a PDF, every narrative in a case - and
    #: wants context length. This sees forty short strings and wants
    #: throughput: it is the largest phase of a round by call count, and on a
    #: reasoning model most of each call is spent thinking about a line that
    #: says "stationery". A deployment should be able to put a fast model here
    #: without putting it on the agent that reads a fifty-page submission.
    CLASSIFICATION = "CLASSIFICATION_MODEL"
    SAMPLE_DRAFTING = "SAMPLE_DRAFTING_MODEL"
    #: Answering an auditor's question about the case they are looking at.
    #:
    #: Its own role for a reason particular to how the chat is built rather
    #: than to what it costs. Every other model-facing path here is trusted to
    #: have got its answer right, and a weaker model on one of them fails
    #: quietly. This one is not trusted: the arithmetic is recomputed in Python
    #: before the model is asked anything, and four guards run over what comes
    #: back - a figure that is not in the case, a figure described as something
    #: it is not, a citation that resolves to nothing, an article number nobody
    #: retrieved. A model that fabricates any of those is caught and made to
    #: answer again.
    #:
    #: So this is the one workload where the cost of a weaker model is a retry
    #: rather than a wrong answer an auditor acts on, and the deployment should
    #: be able to say so.
    #:
    #: It was AUDIT_REASONING, which is the role the hypothesis calls use: the
    #: same budget, and on a reasoning model the budget is the thinking
    #: allowance spent before a word is written. A one-line question about a
    #: figure was being given the deliberation of an audit hypothesis, with an
    #: auditor watching the screen for it - which is the one place in this
    #: platform where latency is felt rather than waited out.
    #:
    #: What to watch is the guard-failure rate, not the speed. A model that
    #: trips a guard costs two calls and gains nothing, and the guards already
    #: report what they caught.
    CASE_CHAT = "CASE_CHAT_MODEL"
    EMBEDDING = "EMBEDDING_MODEL"


#: Roles that produce text. EMBEDDING is handled by the embedding path instead.
GENERATION_ROLES: tuple[ModelRole, ...] = (
    ModelRole.AUDIT_REASONING,
    ModelRole.DOCUMENT_ANALYSIS,
    ModelRole.RAG_GENERATION,
    ModelRole.REPORT_GENERATION,
    ModelRole.CLASSIFICATION,
    ModelRole.SAMPLE_DRAFTING,
    ModelRole.CASE_CHAT,
)
