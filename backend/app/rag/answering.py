"""Grounded answering, and the two confidences that must not be confused.

The generation step is deliberately thin. Retrieval has already decided what
the model may see and what it may cite; this assembles the call, validates what
came back against what was sent, and derives the gradings in Python.

**Retrieval confidence and conclusion confidence are different things**, and
collapsing them is the failure this module exists to prevent. Article 53 can be
retrieved with every arm agreeing and still say nothing about whether this
taxpayer complied with it. A high retrieval score is evidence that the right
rule was found. It is not evidence that the rule was broken.

So two gradings are produced, separately, and both are computed here from the
record rather than asked of the model:

``retrieval_confidence``
    How well the corpus answered the question. From how many arms agreed, how
    the top candidate scored, whether an article was named outright, whether the
    applicable version could be established.

``assessment_confidence``
    How well the case evidence stands against the requirement. From what the
    model reported holding and missing, bounded by the retrieval grading - a
    conclusion cannot be better evidenced than the provision it rests on.

A model's own "HIGH" is fake precision an auditor cannot argue with. A grading
derived from the record can be checked, and disagreed with.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import prompts
from ..llm import CallContext, LLMService, ModelRole
from . import context as context_builder
from . import retrieval
from .config import RagSettings, get_rag_settings


class Grade(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    #: Nothing was retrieved, so there is nothing to grade.
    NONE = "NONE"


class Conclusion(StrEnum):
    """What the assessment came to. Never a bare compliant/non-compliant."""

    SUPPORTED_FINDING = "SUPPORTED_FINDING"
    POTENTIAL_FINDING = "POTENTIAL_FINDING"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    #: No provision was found that reaches the question. Distinct from having
    #: found one and being unable to test it.
    INSUFFICIENT_REGULATORY_SUPPORT = "INSUFFICIENT_REGULATORY_SUPPORT"


#: What the system says when the corpus does not answer. Fixed wording, so it
#: cannot drift into something that sounds like a finding.
NO_SUPPORT = "No sufficiently reliable regulatory provision was identified to support this conclusion."


@dataclass(slots=True)
class Answer:
    """A grounded answer, with everything it rests on."""

    question: str
    text: str
    answered: bool
    citations: list[str] = field(default_factory=list)
    #: Identifiers the model produced that were not retrieved. Removed from the
    #: answer, and kept here because a model reaching for one is a defect worth
    #: seeing rather than an error to swallow.
    rejected_citations: list[str] = field(default_factory=list)
    stated_versus_inferred: list[dict] = field(default_factory=list)
    retrieval_confidence: Grade = Grade.NONE
    retrieval_basis: str = ""
    result: retrieval.Result | None = None
    package: context_builder.Package | None = None
    notes: list[str] = field(default_factory=list)
    model: str = ""
    prompt_version: str = ""

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.text,
            "answered": self.answered,
            "citations": self.citations,
            "rejected_citations": self.rejected_citations,
            "stated_versus_inferred": self.stated_versus_inferred,
            "retrieval_confidence": self.retrieval_confidence.value,
            "retrieval_basis": self.retrieval_basis,
            "notes": self.notes,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "retrieval": self.result.as_dict() if self.result else None,
            "context": self.package.as_dict() if self.package else None,
        }


@dataclass(slots=True)
class Assessment:
    """A regulatory assessment of one thing the deterministic layer measured."""

    issue: str
    observed_evidence: str
    regulatory_requirement: str
    assessment: str
    supporting_evidence: list[str] = field(default_factory=list)
    contradicting_evidence: list[str] = field(default_factory=list)
    missing_evidence: list[str] = field(default_factory=list)
    conclusion: Conclusion = Conclusion.INSUFFICIENT_REGULATORY_SUPPORT
    #: Both, always, and never merged.
    retrieval_confidence: Grade = Grade.NONE
    assessment_confidence: Grade = Grade.NONE
    confidence_basis: str = ""
    citations: list[str] = field(default_factory=list)
    rejected_citations: list[str] = field(default_factory=list)
    result: retrieval.Result | None = None
    package: context_builder.Package | None = None
    notes: list[str] = field(default_factory=list)
    model: str = ""
    prompt_version: str = ""

    def as_dict(self) -> dict:
        return {
            "issue_identified": self.issue,
            "observed_evidence": self.observed_evidence,
            "regulatory_requirement": self.regulatory_requirement,
            "assessment_against_available_evidence": self.assessment,
            "supporting_evidence": self.supporting_evidence,
            "contradicting_evidence": self.contradicting_evidence,
            "missing_evidence": self.missing_evidence,
            "conclusion": self.conclusion.value,
            "retrieval_confidence": self.retrieval_confidence.value,
            "assessment_confidence": self.assessment_confidence.value,
            "confidence_basis": self.confidence_basis,
            "regulatory_citations": [
                item.as_dict()
                for item in (self.result.evidence if self.result else [])
                if item.citation_id in self.citations
            ],
            "rejected_citations": self.rejected_citations,
            "notes": self.notes,
            "model": self.model,
            "prompt_version": self.prompt_version,
        }


# ------------------------------------------------------------------- grading
def grade_retrieval(result: retrieval.Result, settings: RagSettings) -> tuple[Grade, str]:
    """How well the corpus answered, from the retrieval record alone."""
    if not result.evidence:
        return Grade.NONE, "Nothing was retrieved above the minimum score."

    top = result.evidence[0]
    arms = set(top.arms)
    reasons: list[str] = []

    if "exact" in arms:
        reasons.append("the question named the article and the index holds it")
    if len(arms) >= 2:
        reasons.append(f"{len(arms)} independent retrieval methods agreed on the top passage")
    if top.retrieval_score >= settings.rag_min_score * 3:
        reasons.append("the top passage scored well clear of the threshold")
    if top.authority_rank <= 20:
        reasons.append("the top passage is primary legislation or a regulation made under it")
    if not result.versions.confident:
        reasons.append("but which version applied to the period could not be established")

    if "exact" in arms or (len(arms) >= 2 and result.versions.confident):
        grade = Grade.HIGH
    elif len(arms) >= 2 or top.retrieval_score >= settings.rag_min_score * 2:
        grade = Grade.MEDIUM
    else:
        grade = Grade.LOW

    if not result.versions.confident and grade is Grade.HIGH:
        grade = Grade.MEDIUM

    return grade, "; ".join(reasons) or "one retrieval method returned it, at a modest score"


def grade_assessment(
    conclusion: Conclusion,
    retrieval_grade: Grade,
    *,
    supporting: int,
    contradicting: int,
    missing: int,
) -> tuple[Grade, str]:
    """How well the conclusion is evidenced. Bounded by the retrieval grading.

    A conclusion cannot be better evidenced than the provision it rests on, and
    missing evidence is what keeps a finding provisional however confident the
    prose sounds.
    """
    if conclusion is Conclusion.INSUFFICIENT_REGULATORY_SUPPORT:
        return Grade.NONE, "No provision was found that reaches the question."
    if retrieval_grade is Grade.NONE:
        return Grade.NONE, "Nothing was retrieved, so there is no requirement to assess against."

    ceiling = {Grade.HIGH: Grade.HIGH, Grade.MEDIUM: Grade.MEDIUM, Grade.LOW: Grade.LOW}[retrieval_grade]

    if conclusion is Conclusion.INSUFFICIENT_EVIDENCE:
        return Grade.LOW, (
            f"{missing} item(s) of evidence are outstanding, so the requirement could not be "
            "tested against what is held."
        )

    if supporting and not missing and not contradicting:
        grade = Grade.HIGH
        basis = f"{supporting} item(s) of evidence support it and nothing outstanding contradicts it"
    elif supporting and missing:
        grade = Grade.MEDIUM
        basis = (
            f"{supporting} item(s) support it, but {missing} item(s) of evidence are still needed "
            "before it can be put to the taxpayer"
        )
    elif contradicting:
        grade = Grade.LOW
        basis = f"{contradicting} item(s) of evidence argue against it"
    else:
        grade = Grade.LOW
        basis = "the conclusion rests on the provision rather than on evidence held in the case"

    order = [Grade.LOW, Grade.MEDIUM, Grade.HIGH]
    if order.index(grade) > order.index(ceiling):
        grade = ceiling
        basis = f"{basis}, but capped by how well the provision itself was established"
    return grade, basis


# ------------------------------------------------------------------ answering
def validate_citations(raw: object, allowed: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Keeps the identifiers that were retrieved; reports the rest.

    This is the last gate before a citation reaches an auditor. A model that
    produces an identifier it was not given has invented an article number, and
    it does not matter how plausible it looks.
    """
    if not isinstance(raw, list):
        return [], []
    permitted = set(allowed)
    kept, rejected = [], []
    for value in raw:
        text = str(value).strip()
        if not text:
            continue
        (kept if text in permitted else rejected).append(text)
    return list(dict.fromkeys(kept)), list(dict.fromkeys(rejected))


async def complete_grounded(
    llm: LLMService,
    template,
    *,
    case_id: str | None,
    agent: str,
    fields: dict,
    sources: tuple[str, ...] = (),
):
    """One grounded call, with the identifiers it was given on the trace.

    Public because it is the shape every grounded call takes, not only this
    module's two: what a model may cite is recorded beside what it answered, so
    a citation stored on a finding can be checked later against what could
    possibly have produced it.
    """
    result = await llm.complete(
        role=ModelRole.RAG_GENERATION,
        messages=template.render(**fields),
        json_output=True,
        context=CallContext(
            agent=agent,
            case_id=case_id,
            prompt_version=template.version,
            # The identifiers the model was given. On the trace they are the
            # record of what this answer could possibly have rested on, so a
            # citation stored on a finding can be checked against it later.
            retrieval_sources=sources,
        ),
    )
    try:
        payload = json.loads(result.text)
    except json.JSONDecodeError:
        return {}, result.model
    return (payload if isinstance(payload, dict) else {}), result.model


def _period(request: retrieval.Request) -> str:
    if request.tax_period_start or request.tax_period_end:
        return f"{request.tax_period_start or 'unspecified'} to {request.tax_period_end or 'unspecified'}"
    return "not specified"


async def answer(
    session: AsyncSession,
    llm: LLMService,
    request: retrieval.Request,
    *,
    settings: RagSettings | None = None,
    template=None,
    extra_fields: dict | None = None,
) -> Answer:
    """Retrieves, then answers from what was retrieved and nothing else.

    ``template`` and ``extra_fields`` exist so a caller that asks a differently
    shaped question - a follow-up inside a conversation, say - reuses this
    function rather than copying it. What would be copied is the citation gate:
    :func:`validate_citations` is the last thing standing between an auditor and
    an invented article number, and a second implementation of it beside this
    one is a second thing to keep correct. Any template passed here has to ask
    for the same JSON keys, which is the one obligation that comes with it.
    """
    settings = settings or get_rag_settings()
    template = template or prompts.REGULATORY_RAG
    result = await retrieval.search(session, llm, request, settings=settings)
    package = await context_builder.build(session, result, settings=settings)
    grade, basis = grade_retrieval(result, settings)

    reply = Answer(
        question=request.query,
        text="",
        answered=False,
        retrieval_confidence=grade,
        retrieval_basis=basis,
        result=result,
        package=package,
        notes=list(result.notes) + list(package.notes),
        prompt_version=template.version,
    )

    if not package.blocks:
        reply.text = NO_SUPPORT
        return reply

    payload, model = await complete_grounded(
        llm,
        template,
        case_id=request.case_id,
        agent=template.name,
        fields={
            "question": request.query,
            "period": _period(request),
            "context": package.render(),
            **(extra_fields or {}),
        },
        sources=package.citation_ids,
    )
    reply.model = model
    if not payload:
        reply.text = (
            "The regulatory provisions below were retrieved, but no grounded answer could be "
            "produced from them. The passages themselves are the useful output here."
        )
        return reply

    kept, rejected = validate_citations(payload.get("citations"), package.citation_ids)
    reply.text = str(payload.get("answer") or "").strip() or NO_SUPPORT
    reply.answered = bool(payload.get("answered", True)) and bool(kept)
    reply.citations = kept
    reply.rejected_citations = rejected
    stated = payload.get("stated_versus_inferred")
    reply.stated_versus_inferred = stated if isinstance(stated, list) else []

    if rejected:
        reply.notes.append(
            f"{len(rejected)} citation(s) the model produced were not among the passages it was "
            f"given and have been removed: {rejected}. Only retrieved identifiers may be cited."
        )
    if not kept:
        reply.notes.append("The answer cited nothing that was retrieved, so it is reported as unsupported.")
    return reply


async def assess(
    session: AsyncSession,
    llm: LLMService,
    request: retrieval.Request,
    *,
    observation: str,
    evidence_held: str,
    settings: RagSettings | None = None,
) -> Assessment:
    """Assesses one measured observation against the provisions retrieved for it.

    The observation comes from the deterministic layer and is passed through
    untouched. Nothing here recomputes it, and the prompt says so: the model's
    job is the comparison against the requirement, not the arithmetic.
    """
    settings = settings or get_rag_settings()
    result = await retrieval.search(session, llm, request, settings=settings)
    package = await context_builder.build(session, result, settings=settings)
    retrieval_grade, retrieval_basis = grade_retrieval(result, settings)

    outcome = Assessment(
        issue=request.query,
        observed_evidence=observation,
        regulatory_requirement="",
        assessment="",
        retrieval_confidence=retrieval_grade,
        result=result,
        package=package,
        notes=list(result.notes) + list(package.notes),
        prompt_version=prompts.REGULATORY_ASSESSMENT.version,
    )

    if not package.blocks:
        outcome.conclusion = Conclusion.INSUFFICIENT_REGULATORY_SUPPORT
        outcome.regulatory_requirement = NO_SUPPORT
        outcome.assessment = (
            "No provision was retrieved for this observation, so there is no requirement to "
            "assess the evidence against. The observation stands as something measured, without "
            "a regulatory basis."
        )
        outcome.assessment_confidence, outcome.confidence_basis = grade_assessment(
            outcome.conclusion, retrieval_grade, supporting=0, contradicting=0, missing=0
        )
        return outcome

    payload, model = await complete_grounded(
        llm,
        prompts.REGULATORY_ASSESSMENT,
        case_id=request.case_id,
        agent="regulatory_assessment",
        fields={
            "case_id": request.case_id or "unassigned",
            "period": _period(request),
            "observation": observation,
            "evidence_held": evidence_held or "Nothing beyond the observation above.",
            "context": package.render(),
        },
        sources=package.citation_ids,
    )
    outcome.model = model
    if not payload:
        outcome.conclusion = Conclusion.INSUFFICIENT_EVIDENCE
        outcome.assessment = (
            "Provisions were retrieved but no assessment could be produced. They are listed "
            "below for the auditor to read directly."
        )
        outcome.assessment_confidence, outcome.confidence_basis = grade_assessment(
            outcome.conclusion, retrieval_grade, supporting=0, contradicting=0, missing=0
        )
        return outcome

    kept, rejected = validate_citations(payload.get("citations"), package.citation_ids)
    outcome.issue = str(payload.get("issue") or request.query)
    outcome.regulatory_requirement = str(payload.get("regulatory_requirement") or "")
    outcome.assessment = str(payload.get("assessment") or "")
    outcome.supporting_evidence = _strings(payload.get("supporting_evidence"))
    outcome.contradicting_evidence = _strings(payload.get("contradicting_evidence"))
    outcome.missing_evidence = _strings(payload.get("missing_evidence"))
    outcome.citations = kept
    outcome.rejected_citations = rejected

    try:
        outcome.conclusion = Conclusion(str(payload.get("conclusion", "")).upper())
    except ValueError:
        outcome.conclusion = Conclusion.INSUFFICIENT_EVIDENCE
        outcome.notes.append(
            "The model did not return one of the permitted conclusions, so the assessment is "
            "recorded as insufficient evidence rather than being interpreted."
        )

    # A finding whose citations were all invented is not a finding. It is
    # downgraded here rather than shown with the invented basis removed and the
    # conclusion left standing.
    if not kept and outcome.conclusion in {
        Conclusion.SUPPORTED_FINDING,
        Conclusion.POTENTIAL_FINDING,
    }:
        outcome.conclusion = Conclusion.INSUFFICIENT_REGULATORY_SUPPORT
        outcome.notes.append(
            "The assessment reached a finding without citing any provision it was given, so it is "
            "reported as having no regulatory support."
        )
    if rejected:
        outcome.notes.append(
            f"{len(rejected)} citation(s) were removed because they were not retrieved: {rejected}."
        )

    outcome.assessment_confidence, outcome.confidence_basis = grade_assessment(
        outcome.conclusion,
        retrieval_grade,
        supporting=len(outcome.supporting_evidence),
        contradicting=len(outcome.contradicting_evidence),
        missing=len(outcome.missing_evidence),
    )
    outcome.confidence_basis = f"Retrieval: {retrieval_basis}. Assessment: {outcome.confidence_basis}."
    return outcome


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]
