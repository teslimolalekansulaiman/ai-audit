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
    #: Proposing explanations for a flag the deterministic layer raised.
    #:
    #: Split from AUDIT_REASONING because it is the cheaper half of the
    #: reasoning: it receives a computed summary and never a register, its
    #: output is stored apart from every measured value so it can never be
    #: mistaken for a measurement, and a shape it cannot produce returns nothing
    #: and leaves the round standing without a hypothesis.
    HYPOTHESIS = "HYPOTHESIS_MODEL"
    #: Arguing that a hypothesis is wrong, from the claim and the evidence
    #: alone - never the reasoning that produced the claim.
    #:
    #: Its own role so a deployment can price it separately, and the thing to
    #: know before doing so: this is the quality control on every finding, and
    #: it fails quietly. A weak challenge is indistinguishable from a
    #: hypothesis that survived scrutiny, so a model too small for it makes the
    #: findings read better while making them worse. The unchallenged rate is
    #: the number to watch.
    CHALLENGE = "CHALLENGE_MODEL"
    #: Putting an email the auditor wrote into Arabic, under the original, in
    #: the box they are writing it in.
    #:
    #: Its own role because nothing else here is like it: no judgement about an
    #: audit, no reading of a document, nothing counted - the whole answer is
    #: the auditor's own text in another language, while they wait for it. It
    #: wants the quickest model that writes good Arabic, and a deployment
    #: should be able to give it one without moving any work that produces a
    #: finding.
    #:
    #: What makes a lighter model safe here is checked in Python rather than
    #: hoped for: every figure in the email has to come back exactly as it was
    #: written, and a translation that loses or changes one never reaches the
    #: box.
    TRANSLATION = "TRANSLATION_MODEL"
    EMBEDDING = "EMBEDDING_MODEL"


#: How much thinking a role is worth, where the model takes such direction and
#: the deployment has not said otherwise.
#:
#: The roles exist precisely because these workloads are not alike, and depth is
#: the axis they differ on most. Reading a column of purchase descriptions and
#: reasoning about whether a narrative explains an anomaly away are both "a
#: model call" and nothing else about them is the same: one applies a criterion
#: to short text many times over, the other is the judgement an auditor signs.
#:
#: Named here rather than left to the model because the engine knows which it
#: is asking for and the model does not. A reader thinking hard about a
#: description is latency the round pays for every line and gets nothing back:
#: the answer to "is this hospitality" does not improve with deliberation, and
#: the figures that follow are summed in Python from the rows it named.
#:
#: Absent means the model's own default, which is what the roles that produce
#: findings want. A deployment overrides any of it - LLM_ROLE_OVERRIDES, or
#: REASONING_EFFORT for all of them - and this is only the floor under that.
DEFAULT_EFFORT: dict[ModelRole, str] = {
    #: Applying somebody else's criteria to many short strings.
    ModelRole.CLASSIFICATION: "low",
    #: Comprehending a register, a sheet, a narrative. Reading is not reasoning
    #: - the deployment that first said so moved this role onto its own model
    #: for exactly this reason, and effort is the other half of that move.
    ModelRole.DOCUMENT_ANALYSIS: "low",
    #: A fictitious taxpayer on a form, which nobody relies on.
    ModelRole.SAMPLE_DRAFTING: "low",
    #: An auditor waiting for an answer in a panel. The guards catch what it
    #: invents, and they do not get better at it when the model thinks longer.
    ModelRole.CASE_CHAT: "low",
    #: The auditor's own email in another language, while they wait for it.
    #: Translating is not deliberating, and the figures are checked in Python.
    ModelRole.TRANSLATION: "low",
}


#: Roles that produce text. EMBEDDING is handled by the embedding path instead.
GENERATION_ROLES: tuple[ModelRole, ...] = (
    ModelRole.AUDIT_REASONING,
    ModelRole.DOCUMENT_ANALYSIS,
    ModelRole.RAG_GENERATION,
    ModelRole.REPORT_GENERATION,
    ModelRole.CLASSIFICATION,
    ModelRole.SAMPLE_DRAFTING,
    ModelRole.CASE_CHAT,
    ModelRole.HYPOTHESIS,
    ModelRole.CHALLENGE,
    ModelRole.TRANSLATION,
)
