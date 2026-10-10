"""Which provision founds a check, established rather than guessed.

Every check this platform runs is either founded on a provision of the VAT law
or its Implementing Regulations, or it is not - and both are answers an auditor
can work with. What they cannot work with is a plausible article nobody chose,
which is what the platform produced for a long time and what this module
replaces.

**What was wrong.** A flag's regulatory basis was the top two hits of a vector
search over the flag's topic words. Nothing judged them. Two runs over identical
evidence could cite differently, and a passage that merely shares vocabulary
with a check ranks as well as the article that governs it: a zero-rating
evidence question was founded on the rule about time of supply, because both
mention exports.

**What is right is not "stop retrieving".** The corpus is exactly where the
answer lives, and :mod:`app.rag` already retrieves from it properly - query
understanding, version resolution, several arms fused, reranking. What was
missing is the step after: somebody has to read the retrieved provision against
the check and say whether it founds it. That is the whole of this module.

So the shape is retrieve, then judge, then cite only what survives:

    the check, as a question about a requirement
      -> the retrieval pipeline, versioned to the period
      -> a model that reads the extracts and answers FOUNDS or UNRELATED
      -> citations validated against what was actually retrieved
      = a basis, or NOT_FOUND with the reason

Four properties, and each is a way the old path was wrong:

**UNRELATED is a real answer and the common one.** A check about bank deposits
will retrieve articles about bank deposits that impose no requirement on it.
Saying so is the useful answer; ranking them and citing the best is not.

**Nothing invented survives.** The model may only cite identifiers it was given,
and :func:`app.rag.answering.validate_citations` drops the rest. A verdict of
FOUNDS whose citations were all invented is downgraded here, not shown with the
invented basis quietly removed.

**The grade is Python's, from the retrieval record.** How many arms agreed, how
the top passage scored, whether the version in force could be established. A
model's own confidence in its answer would be a number nobody can argue with.

**A basis belongs to the check, not to the case.** Which article founds
PR-BLK-001 has the same answer on every case, so it is established once against
a corpus version and read back afterwards - which is also what stops two rounds
citing differently. :mod:`app.investigation.basis_store` holds that half.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import prompts
from ..llm.service import LLMService
from ..rag import answering, retrieval
from ..rag import context as context_builder
from ..rag.config import RagSettings, get_rag_settings


class Verdict(StrEnum):
    """What came of asking which provision founds a check.

    Five, and the last three are all "no basis" for different reasons. An
    auditor does something different about each: an unrelated retrieval is the
    corpus answering, a corpus that is not loaded is a deployment step, and a
    model that could not be reached is a fault.
    """

    #: An extract states the requirement this check tests.
    FOUNDS = "FOUNDS"
    #: Provisions were retrieved, read, and none of them founds it. The corpus
    #: answered; the answer is that this check has no regulatory basis in it.
    UNRELATED = "UNRELATED"
    #: Nothing was retrieved that reaches the question at all.
    NOT_FOUND = "NOT_FOUND"
    #: No corpus is loaded, so nothing could be looked for.
    NO_CORPUS = "NO_CORPUS"
    #: A model could not be reached, or did not answer in the shape asked for.
    NO_MODEL = "NO_MODEL"


#: What a screen prints where no provision was established. Fixed wording, so
#: it cannot drift into something that reads like a finding or like an omission.
NOT_ESTABLISHED = "No regulatory basis established"

#: How many of the passages put to the reading are kept to be shown. The ones
#: it ranked first; past three an auditor is reading search results.
RETRIEVED_SHOWN = 3

_WHY: dict[Verdict, str] = {
    Verdict.UNRELATED: (
        "The regulations were searched and the provisions retrieved were read against this check. "
        "None of them imposes the requirement it tests, so it has no regulatory basis in the "
        "corpus as loaded."
    ),
    Verdict.NOT_FOUND: (
        "The regulations were searched and nothing was retrieved that reaches this check, so no "
        "provision could be read against it."
    ),
    Verdict.NO_CORPUS: (
        "No regulatory corpus is loaded, so no provision could be looked for. This is a statement "
        "about the platform and not about the check."
    ),
    Verdict.NO_MODEL: (
        "Provisions were retrieved but nothing could read them against this check, so whether any "
        "of them founds it is unestablished. They are not cited."
    ),
}


@dataclass(frozen=True, slots=True)
class Subject:
    """The check a basis is being established for, in its own words.

    Deliberately not the check's topic words. "input tax, non-deductible,
    blocked expenses" retrieves everything about input tax; "whether the input
    tax on a purchase may be deducted" is a question about a requirement, and
    the retrieval pipeline's first stage is built to read one.
    """

    #: What the platform files this check under, e.g. "PR-BLK-001".
    code: str
    title: str
    #: What the check tests, as a clause completing "whether ...".
    asks: str
    #: What it is put to. Empty where the check is not about a population.
    population: str = ""

    @property
    def question(self) -> str:
        """The question put to the corpus.

        Phrased as a request for the provision rather than for the topic,
        because that is what is being asked. A query of topic words returns the
        articles that talk about the topic; this one is looking for the article
        that imposes the requirement.
        """
        return (
            f"Which provision of the VAT law or its Implementing Regulations imposes the "
            f"requirement that {self.asks}?"
        )


@dataclass(frozen=True, slots=True)
class Provision:
    """One provision cited as founding a check.

    Carries its own identifier and its effective dates, so a reader can resolve
    it back to a page of a specific version rather than take the reference on
    trust.
    """

    citation_id: str
    #: The article as the corpus writes it. Never composed here from parts.
    reference: str
    document_title: str
    document_code: str
    extract: str
    effective_from: date | None = None
    effective_to: date | None = None
    #: The article's own heading, where the corpus gives it one.
    title: str = ""

    @classmethod
    def of(cls, item: retrieval.Evidence) -> Provision:
        return cls(
            citation_id=item.citation_id,
            reference=item.reference,
            document_title=item.document_title,
            document_code=item.document_code,
            extract=item.text[:1200],
            effective_from=item.effective_from,
            effective_to=item.effective_to,
            title=item.article_title,
        )

    def as_dict(self) -> dict:
        return {
            "citation_id": self.citation_id,
            "article": self.reference,
            "title": self.title,
            "document": self.document_title,
            "document_code": self.document_code,
            "extract": self.extract,
            "effective_from": self.effective_from.isoformat() if self.effective_from else "",
            "effective_to": self.effective_to.isoformat() if self.effective_to else "",
        }


@dataclass(slots=True)
class Basis:
    """What founds one check, or the reason nothing does."""

    subject: str
    verdict: Verdict = Verdict.NOT_FOUND
    provisions: tuple[Provision, ...] = ()
    #: What the search returned and was read against the check, whichever way
    #: the reading went - the passages an auditor can read for themselves.
    #: Never a basis: :attr:`provisions` is the only thing a check may be said
    #: to rest on, and these are kept apart from it so that a passage sharing
    #: a check's vocabulary is shown as what it is rather than cited.
    retrieved: tuple[Provision, ...] = ()
    #: What the cited provisions require, in their own terms. Empty unless the
    #: verdict is FOUNDS.
    requirement: str = ""
    #: Why it founds the check, or why nothing given does.
    reason: str = ""
    #: How well the corpus answered. Never how sure the model is.
    retrieval_confidence: answering.Grade = answering.Grade.NONE
    confidence_basis: str = ""
    #: Identifiers the model produced that were never retrieved. Kept because a
    #: model reaching for one is worth seeing.
    rejected_citations: tuple[str, ...] = ()
    notes: list[str] = field(default_factory=list)
    model: str = ""
    prompt_version: str = ""

    @property
    def established(self) -> bool:
        """Whether this check may state an article at all."""
        return self.verdict is Verdict.FOUNDS and bool(self.provisions)

    @property
    def articles(self) -> tuple[str, ...]:
        return tuple(p.reference for p in self.provisions if p.reference)

    def sentence(self) -> str:
        """The one line a screen prints, whichever way it went."""
        if self.established:
            return ", ".join(self.articles)
        return NOT_ESTABLISHED

    def as_dict(self) -> dict:
        return {
            "subject": self.subject,
            "verdict": self.verdict.value,
            "established": self.established,
            "sentence": self.sentence(),
            "articles": list(self.articles),
            "requirement": self.requirement,
            "reason": self.reason or _WHY.get(self.verdict, ""),
            "retrieval_confidence": self.retrieval_confidence.value,
            "confidence_basis": self.confidence_basis,
            "provisions": [p.as_dict() for p in self.provisions],
            "retrieved_provisions": [p.as_dict() for p in self.retrieved],
            "rejected_citations": list(self.rejected_citations),
            "notes": list(self.notes),
            "model": self.model,
            "prompt_version": self.prompt_version,
        }


def unestablished(subject: str, verdict: Verdict, *, note: str = "") -> Basis:
    """A basis that was not established, saying which of the reasons it was."""
    found = Basis(subject=subject, verdict=verdict, reason=_WHY.get(verdict, ""))
    if note:
        found.notes.append(note)
    return found


async def establish(
    session: AsyncSession,
    llm: LLMService,
    subject: Subject,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    case_reference: str | None = None,
    settings: RagSettings | None = None,
) -> Basis:
    """The provision that founds this check, or the reason none does.

    Retrieval decides what may be cited; the model decides whether any of it
    founds the check; Python decides what the answer rests on. None of the three
    does another's job, which is the arrangement the old path collapsed.
    """
    settings = settings or get_rag_settings()
    request = retrieval.Request(
        query=subject.question,
        tax_period_start=period_start,
        tax_period_end=period_end,
        case_id=case_reference,
    )
    result = await retrieval.search(session, llm, request, settings=settings)
    package = await context_builder.build(session, result, settings=settings)

    if not package.blocks:
        # Two different silences. A corpus that holds nothing is a deployment
        # state; a corpus that held nothing for this question is the corpus
        # answering, and only the second says anything about the check.
        empty = Verdict.NO_CORPUS if not result.versions.version_ids else Verdict.NOT_FOUND
        found = unestablished(subject.code, empty)
        found.notes.extend(result.notes)
        found.notes.extend(package.notes)
        return found

    # What the reading is about to be given, kept whichever way it goes. Read
    # in the order the passages were put to it, which is the order they ranked.
    by_id = {item.citation_id: item for item in result.evidence}
    retrieved = tuple(
        Provision.of(item)
        for citation in package.citation_ids[:RETRIEVED_SHOWN]
        if (item := by_id.get(citation)) is not None
    )

    grade, why = answering.grade_retrieval(result, settings)
    payload, model = await answering.complete_grounded(
        llm,
        prompts.REGULATORY_BASIS,
        case_id=case_reference,
        agent="regulatory-basis",
        fields={
            "code": subject.code,
            "title": subject.title,
            "asks": subject.asks,
            "population": subject.population or "not stated",
            "context": package.render(),
        },
        sources=package.citation_ids,
    )

    found = Basis(
        subject=subject.code,
        retrieved=retrieved,
        retrieval_confidence=grade,
        confidence_basis=why,
        model=model,
        prompt_version=prompts.REGULATORY_BASIS.version,
        notes=list(result.notes) + list(package.notes),
    )
    if not payload:
        found.verdict = Verdict.NO_MODEL
        found.reason = _WHY[Verdict.NO_MODEL]
        return found

    kept, rejected = answering.validate_citations(payload.get("citations"), package.citation_ids)
    found.rejected_citations = tuple(rejected)
    if rejected:
        found.notes.append(
            f"{len(rejected)} citation(s) were removed because they were not retrieved: {rejected}."
        )

    try:
        verdict = Verdict(str(payload.get("verdict", "")).strip().upper())
    except ValueError:
        verdict = Verdict.UNRELATED
        found.notes.append(
            "The model did not answer FOUNDS or UNRELATED, so the check is recorded as having no "
            "established basis rather than having its answer interpreted."
        )
    if verdict not in (Verdict.FOUNDS, Verdict.UNRELATED):
        # The other three are states this module establishes, never answers the
        # model may give itself. A model reporting NO_CORPUS would be reporting
        # on the platform.
        verdict = Verdict.UNRELATED

    if verdict is Verdict.FOUNDS and not kept:
        # Founded on nothing it was given. Downgraded rather than shown with the
        # invented citation stripped out and the verdict left standing, which
        # would read as an article the platform simply forgot to print.
        verdict = Verdict.UNRELATED
        found.notes.append(
            "The answer founded this check on no provision it was given, so it is recorded as "
            "having no established basis."
        )

    found.verdict = verdict
    found.reason = str(payload.get("reason") or "").strip() or _WHY.get(verdict, "")
    if verdict is Verdict.FOUNDS:
        found.requirement = str(payload.get("requirement") or "").strip()
        found.provisions = tuple(
            Provision.of(item) for citation in kept if (item := by_id.get(citation)) is not None
        )
        if not found.provisions:
            found.verdict = Verdict.UNRELATED
            found.reason = _WHY[Verdict.UNRELATED]
    return found


__all__ = ["NOT_ESTABLISHED", "Basis", "Provision", "Subject", "Verdict", "establish", "unestablished"]
