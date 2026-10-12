"""The corpus as an origin of findings, not an annotation on them.

The deterministic rules and the reconciliation bridges answer questions someone
wrote down before the file arrived. That is their strength - they are testable,
repeatable and cheap - and it is also their ceiling: a rule catalogue can only
find what its author already knew to look for. A register line reading
"ضيافة - حفل تكريم الموظفين" breaches no arithmetic. Every total foots, the VAT
computes at fifteen per cent, the bridge reconciles to the riyal, and the input
tax on it is not deductible.

Nothing in ``app/rules`` can reach that, and nothing should try. Deciding that a
line is hospitality is semantics, and CLAUDE.md rule 1 puts semantics outside
deterministic code for a reason that this module inherits: the moment a keyword
list is the classifier, the engine is tuned to the files it has seen and silent
on the ones it has not.

So this layer inverts the direction the corpus was wired in. Retrieval-for-flags
asks *"a rule fired; which article speaks to it?"* - which can only ever decorate
a finding a rule already made. This asks the question the other way round:

    for each article the corpus holds:
        does it demand anything of this file?
        if so, what exactly would you have to look at?
        go and look at it
        and record what you found, and what you could not

Four properties hold it together, and none of them is a prompt instruction.

**The article supplies the criteria, not this module.** There is no branch on an
article number anywhere below, no list of blocked expense types, no sector. An
article produces a line-reading pass because *its own text* describes kinds of
things rather than quantities. Writing ``if article == 50: look_for_hospitality``
would be this file's author deciding the audit, and would fail on the other
seventy-eight.

**The model classifies; Python quantifies.** The classifier is handed
descriptions with the amounts removed, and returns labels. Every figure in the
resulting candidate - how many lines, how much value, how much VAT at risk - is
summed here, from the rows it named. A model that never sees a number cannot
assert one.

**A candidate is not a finding.** The sweep produces something an auditor may
look at, carrying the citation the retrieval layer minted and the rows that
provoked it. Whether the taxpayer breached the article turns on facts the
register does not carry - a statutory obligation to feed staff at the workplace
takes a hospitality line straight back out of Article 50 - so the exceptions the
article itself states are collected and applied, and what remains is a question,
not a verdict.

**Everything swept is recorded, including the nothing.** An auditor who asks
"did you look at Article 37?" gets an answer from a persisted row, not from a
model's recollection. That is CLAUDE.md rule 2 pointed at the corpus instead of
at a column: an article that was never screened and an article screened and
found to impose no testable obligation look identical on a findings screen, and
only one of them means it was considered.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import quantise
from ..ingest.mapper import fold
from ..investigation.enums import REGISTER_DATASETS, DatasetKind
from ..investigation.models import (
    BankLine,
    BusinessProfile,
    CustomsDeclarationLine,
    Dataset,
    LedgerAccount,
    RegisterRow,
)
from ..investigation.orchestrator import build_rule_context
from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from ..llm.config import get_llm_settings
from ..models import AuditCase, Taxpayer
from ..probes import engine as probe_engine
from ..probes.spec import Probe, ProbeField, ProbeStatus, SpecError
from ..rag import indexing, versioning
from ..rag.models import RegulatoryChunk
from . import prompts
from .criteria import (  # noqa: F401 - the sweep is still where callers import these from
    Criteria,
    Label,
    Line,
    LineVerdict,
    Method,
)
from .parsing import parse_object

#: Articles per screening call. Small enough that each is read rather than
#: skimmed, large enough that a 79-article instrument is ten calls and not
#: seventy-nine. A batch that overflows the context silently truncates the
#: tail, which would report unscreened articles as screened.
SCREEN_BATCH = 8

#: Register lines per classification call, for the same reason.
LINE_BATCH = 40

#: How many further passes a line that came back with nothing gets, each at a
#: quarter of the previous batch size.
#:
#: Two, because the cause is a response that overran rather than a model that
#: could not decide, and 40 -> 10 -> 2 covers that: a batch whose tail was lost
#: comes back whole once the batch is small enough to fit. A third pass would
#: be asking a model that has now answered nothing three times, which is a
#: different fault and not one more calls fix.
RETRY_PASSES = 2

#: Rules examined from one article. Each costs a full classification pass over
#: the register, and a model asked to decompose an article will decompose it -
#: so the cap is a cost control, and the remainder is reported rather than
#: dropped quietly.
MAX_PROVISIONS = 4

#: How much of one article's text goes into a screening batch. The whole
#: article where it fits; a screening decision does not usually need the last
#: sub-paragraph, and a truncated tail is marked so the record does not claim
#: the article was read entire.
#: How many model calls may be in flight at once. Bounded rather than
#: unbounded: the work is embarrassingly parallel and a platform is not, and
#: seventy simultaneous requests is how a sweep turns into a rate-limit error
#: that looks like an article finding nothing.
#:
#: Twelve, and six was not a measurement - it was the number chosen when this
#: was the only concurrent thing in the platform. Enrichment has since run
#: twelve hypotheses at a time against the same gateway without a refusal, and
#: the two never overlap: the sweep is a phase of the round and enrichment is
#: the phase after it, so twelve here is not twelve on top of anything.
#:
#: It is the largest phase by far. Measured on one deployment, classification
#: was 76 calls at nineteen seconds - thirteen waves and four minutes, against
#: a round that must finish inside the platform's ten-minute request timeout.
#: Halving the waves is most of the margin.
#:
#: That arithmetic counted the 76 as one pool, and for a long time they were
#: not one: the reading stage awaited a provision at a time, so the pool was a
#: provision's own line batches and the provisions were in series. A round took
#: twenty minutes with this constant reading twelve, which is how the number
#: here and the number on the clock came to disagree. The stage is one pool now,
#: and the comment describes what happens.
#:
#: Note what this does not change: each call to _in_parallel takes its own
#: semaphore, so two stages run one after another each get twelve rather than
#: sharing it. Raising this is the way to add concurrency; running two stages
#: at once would add the same amount while also putting two writers on one
#: session, which is a different and worse problem.
#:
#: If the gateway starts refusing, this is the number to lower, and the
#: refusals will be visible as errors against AUDIT_REASONING_MODEL on
#: /llm/usage rather than as articles that found nothing.
CONCURRENCY = 12


async def _in_parallel(jobs: Sequence[Awaitable[Any]], limit: int | None = None) -> list[Any]:
    """Runs independent work at the same time, a few at a time.

    The sweep's three stages are ordered - screen, then work out how, then read
    - and the work *within* each stage is not. Ten screening batches do not
    depend on one another, and neither do the examinations of two different
    articles. Running them one after another made a sweep minutes long, which
    is the whole reason it sat behind a button nobody pressed.

    Call count is unchanged. This is the same work, waited on once instead of
    seventy times.
    """
    # The number above is what this work wants; the deployment says what its
    # endpoint will take. They are different questions and only the second
    # changes with the models: twelve at once is right against a gateway and
    # eleven of them queueing against a single-slot sidecar, where the round
    # then takes as long as the queue rather than as long as the model.
    limit = get_llm_settings().at_most(CONCURRENCY if limit is None else limit)
    if not jobs:
        return []
    gate = asyncio.Semaphore(limit)

    async def guarded(job: Awaitable[Any]) -> Any:
        async with gate:
            return await job

    return await asyncio.gather(*(guarded(job) for job in jobs))


#: The whole of an article reaches the screener. This is the one length no
#: article is expected to reach - a guard against a corpus entry that turned out
#: to be a whole chapter, not a budget for reading the law.
ARTICLE_CEILING = 40_000

#: Ceiling on lines read for one article. Above it the pass is reported as
#: partial with the count, which is a limitation; silently reading the first
#: N and reporting a clean article is a false pass.
MAX_LINES = 600


class Verdict(StrEnum):
    """What screening made of one article."""

    #: Imposes an obligation this file could be tested against.
    TESTABLE = "TESTABLE"
    #: Imposes an obligation, but nothing held could confirm or deny it.
    NOT_TESTABLE = "NOT_TESTABLE"
    #: Imposes no testable obligation on a taxpayer: a definition, a power
    #: conferred on the Authority, procedure between other parties.
    NO_OBLIGATION = "NO_OBLIGATION"
    #: Screening did not reach it. Never a silent state.
    NOT_SCREENED = "NOT_SCREENED"


@dataclass(frozen=True, slots=True)
class Holdings:
    """What this case's file contains, as the screener is told it.

    Derived by counting, so a register the platform has never seen is described
    the same way as one it has. No taxpayer, sector or format appears.
    """

    datasets: tuple[str, ...]
    fields_with_data: dict[str, tuple[str, ...]]
    row_counts: dict[str, int]
    period_start: date | None
    period_end: date | None
    activities: tuple[str, ...]
    #: What the registers appear to show this business does, read from the
    #: file itself. Empty where nothing could be read, which is a real state -
    #: a case with no premise is screened on its documents alone and says so.
    trades_in: str = ""
    #: The checksums of the files behind the documents. Not shown to anybody:
    #: it is here so the fingerprint changes when a file is replaced by a
    #: different one with the same number of rows.
    checksums: tuple[str, ...] = ()

    def premise(self) -> str:
        """Who this taxpayer is, digested. Any change re-asks everything.

        The half of the screener's input that can move a verdict in either
        direction. A business that sells construction services one round and
        financial services the next is a different question put to every
        article, and a verdict reached against the first answers nothing about
        the second.

        The period is in here although :meth:`describe` does not carry it,
        because :func:`screen` shows it to the model as its own field. It was
        outside the digest entirely, which is the rot the old one-digest
        version claimed to be immune to: "hash what the screener is shown" is
        only true while what it is shown is all in one place, and it was not.
        """
        material = "\n".join(
            [
                "activities: " + ", ".join(self.activities),
                "trades in: " + self.trades_in,
                f"period: {self.period_start} to {self.period_end}",
            ]
        )
        return hashlib.sha256(material.encode()).hexdigest()[:32]

    def holds(self) -> frozenset[str]:
        """One digest per thing the file contains, as a set rather than a hash.

        A set because the question asked of it is not "is this the same file"
        but "did this file only grow", and that is a comparison a hash cannot
        answer. What a new document can do to a verdict runs one way only, and
        :func:`reusable` is what reads the direction.

        Two kinds of token, and both are needed. A document contributes what it
        is, how much of it there is and which of its columns carry data, which
        is what the screener was told. Its checksum contributes separately, so
        a file replaced by a different one of the same shape drops a token and
        adds one rather than looking unchanged - the case the old digest was
        built to catch, kept.
        """
        documents = {
            self._token(
                name,
                str(self.row_counts.get(name, 0)),
                ",".join(self.fields_with_data.get(name, ())),
            )
            for name in self.datasets
        }
        return frozenset(documents | {self._token("file", checksum) for checksum in self.checksums})

    @staticmethod
    def _token(*parts: str) -> str:
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    def describe(self) -> str:
        """The case as the screener is told it: what it does, then what it holds.

        What it does comes first because it is what most article verdicts turn
        on. Screening was told only which columns carried data, so a provision
        about financial services was weighed against a construction company's
        file on the strength of the columns alone - and the two facts that
        would settle it, the registered activity and what the registers show
        the business selling, were both already on this object and shown to
        nobody.
        """
        about = []
        if self.activities:
            about.append(f"Registered activity: {', '.join(self.activities)}.")
        if self.trades_in:
            about.append(f"What the registers appear to show: {self.trades_in}")
        if not self.activities and not self.trades_in:
            about.append("What this business does is not established on this case.")

        if not self.datasets:
            return "\n".join([*about, "Nothing has been uploaded to this case."])

        lines = [*about, "", "Documents held:"]
        for name in self.datasets:
            populated = ", ".join(self.fields_with_data.get(name, ())) or "no populated columns"
            lines.append(f"- {name}: {self.row_counts.get(name, 0)} rows; columns carrying data: {populated}")
        return "\n".join(lines)


async def _trades_in(session: AsyncSession, case_id: uuid.UUID) -> str:
    """What the registers appear to show, where a profile was read.

    Read rather than re-derived: the investigation builds this from the sales
    register earlier in the same round, and deriving it twice would be two
    readings of one file that can disagree.
    """
    profile = await session.scalar(select(BusinessProfile).where(BusinessProfile.case_id == case_id))
    if profile is None or not profile.read:
        return ""
    parts = [profile.activity.strip()]
    if profile.sells:
        parts.append("Sells: " + ", ".join(str(item) for item in profile.sells[:8]))
    if profile.customers:
        parts.append("Customers: " + ", ".join(str(item) for item in profile.customers[:6]))
    return " ".join(part for part in parts if part)


@dataclass(slots=True)
class Candidate:
    """One thing worth an auditor's attention, provoked by one article.

    Every figure here was computed in this module from ``engaged``. The model
    that produced the labels was never shown an amount.
    """

    citation_id: str
    article_number: int | None
    article_title: str
    document_code: str
    obligation: str
    criteria: str
    dataset: str
    #: Which of the article\'s rules this candidate is about. Two candidates
    #: from one article are two questions, and a screen that showed only the
    #: article number would present them as one repeated twice.
    rule: str = ""
    engaged: list[LineVerdict] = field(default_factory=list)
    excluded: list[LineVerdict] = field(default_factory=list)
    unclear: list[LineVerdict] = field(default_factory=list)
    lines_examined: int = 0
    population: int = 0
    amount: Decimal = Decimal("0.00")
    vat_at_risk: Decimal = Decimal("0.00")
    #: Which columns the two figures were summed from, in the words the
    #: population states them in. Carried because the populations are no longer
    #: all registers: an amount summed from a register line, from the value
    #: customs assessed and from a movement on an account are three different
    #: claims, and a bare figure presents them as one. It also says where the
    #: population carries no VAT of its own, so a zero there reads as a column
    #: the file does not have rather than as tax measured at nothing.
    valued_on: str = ""
    what_would_settle_it: str = ""
    #: Where the rule turned on a quantity rather than on what things are: the
    #: question as the engine executed it, and what it came back with. Computed
    #: by the probe engine from parsed rows, never stated by the model that
    #: proposed the question.
    measurement: str = ""
    measured: Decimal | None = None
    probe_key: str = ""
    #: Facts the article itself states would take a line back out of scope.
    disqualifying_facts: tuple[str, ...] = ()

    @property
    def unassessed_share(self) -> Decimal:
        """How much of what was read could not be decided.

        Reported with the candidate rather than buried: a classification that
        could not read a third of the population is a different claim from one
        that read all of it, and the difference is invisible in the count of
        lines that engaged.
        """
        if not self.lines_examined:
            return Decimal("0.00")
        return quantise(Decimal(len(self.unclear)) * 100 / Decimal(self.lines_examined))

    def as_dict(self) -> dict:
        return {
            "citation_id": self.citation_id,
            "article_number": self.article_number,
            "article_title": self.article_title,
            "document_code": self.document_code,
            "obligation": self.obligation,
            "rule": self.rule,
            "criteria": self.criteria,
            "dataset": self.dataset,
            "lines_engaged": len(self.engaged),
            "lines_excluded": len(self.excluded),
            "lines_unclear": len(self.unclear),
            "lines_examined": self.lines_examined,
            "population": self.population,
            "unassessed_percent": str(self.unassessed_share),
            "amount": str(self.amount),
            "vat_at_risk": str(self.vat_at_risk),
            "valued_on": self.valued_on,
            "disqualifying_facts": list(self.disqualifying_facts),
            "what_would_settle_it": self.what_would_settle_it,
            "examples": [{"ref": v.ref, "reason": v.reason} for v in self.engaged[:5]],
        }


@dataclass(slots=True)
class Coverage:
    """One article's record, whatever became of it.

    Written for every article in the resolved versions, including the ones that
    produced nothing. The findings screen shows candidates; this answers the
    question the findings screen cannot: what else was looked at.
    """

    citation_id: str
    article_number: int | None
    article_title: str
    document_code: str
    verdict: Verdict = Verdict.NOT_SCREENED
    obligation: str = ""
    reason: str = ""
    method: Method | None = None
    #: How many separate rules the examination found in this article. Recorded
    #: because "article 50 was examined" means something different when it
    #: carries four requirements and one of them was untestable.
    provisions: int = 0
    #: Who the taxpayer was when this verdict was reached. Empty on a verdict
    #: reached before this was recorded, which is re-screened rather than
    #: assumed to hold.
    premise: str = ""
    #: What the file held when this verdict was reached, as the set of things
    #: in it. ``None`` where it was never recorded - which is not the same as
    #: an empty file, and is re-screened.
    holds: frozenset[str] | None = None
    #: True where the verdict was carried forward rather than asked again.
    carried_forward: bool = False
    lines_examined: int = 0
    lines_unclear: int = 0
    candidate: bool = False
    #: Set when the article's text was cut for the screening call, so the
    #: record does not imply more was read than was.
    truncated: bool = False

    def as_dict(self) -> dict:
        return {
            "citation_id": self.citation_id,
            "article_number": self.article_number,
            "article_title": self.article_title,
            "document_code": self.document_code,
            "verdict": self.verdict.value,
            "obligation": self.obligation,
            "reason": self.reason,
            "method": self.method.value if self.method else None,
            "provisions": self.provisions,
            "lines_examined": self.lines_examined,
            "lines_unclear": self.lines_unclear,
            "candidate": self.candidate,
            "text_truncated": self.truncated,
        }


@dataclass(slots=True)
class SweepResult:
    coverage: list[Coverage] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    versions: versioning.Resolution | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def screened(self) -> int:
        return sum(1 for c in self.coverage if c.verdict is not Verdict.NOT_SCREENED)

    def article(self, number: int, *, document_code: str = "") -> list[Coverage]:
        """What became of one article. The auditor's "did you look at 50?"."""
        return [
            c
            for c in self.coverage
            if c.article_number == number and (not document_code or c.document_code == document_code)
        ]

    def as_dict(self) -> dict:
        return {
            "articles_in_scope": len(self.coverage),
            "articles_screened": self.screened,
            "version_resolution": self.versions.as_dict() if self.versions else None,
            "candidates": [c.as_dict() for c in self.candidates],
            "coverage": [c.as_dict() for c in self.coverage],
            "notes": self.notes,
        }


# ----------------------------------------------------------------- holdings


async def holdings(session: AsyncSession, case_id: uuid.UUID) -> Holdings:  # noqa: C901
    """What the case holds, by counting. No judgement, no vocabulary.

    The screener is told which columns carry data rather than which columns
    exist, because a column present and empty answers nothing, and an article
    screened as testable against an empty column produces a pass that looked.
    """
    case = await session.get(AuditCase, case_id)
    activities: tuple[str, ...] = ()
    if case is not None:
        taxpayer = await session.get(Taxpayer, case.taxpayer_id)
        if taxpayer is not None:
            await session.refresh(taxpayer, ["activities"])
            activities = tuple(a.activity_code for a in sorted(taxpayer.activities, key=lambda a: a.position))

    datasets = (
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )

    names: list[str] = []
    populated: dict[str, tuple[str, ...]] = {}
    counts: dict[str, int] = {}
    readable = (
        "invoice_number",
        "invoice_date",
        "counterparty_tax_id",
        "counterparty_name",
        "description",
        "amount_excl_vat",
        "vat_charged",
        "total_incl_vat",
        "supply_category",
        "vat_rate",
        "recoverable_flag",
        "gl_account",
        "quantity",
        "unit_of_measure",
        "line_type",
    )
    for dataset in datasets:
        name = dataset.kind.value
        names.append(name)
        counts[name] = dataset.row_count
        if dataset.kind not in REGISTER_DATASETS:
            continue
        rows = (
            (await session.execute(select(RegisterRow).where(RegisterRow.dataset_id == dataset.id)))
            .scalars()
            .all()
        )
        populated[name] = tuple(
            field_name
            for field_name in readable
            if any(getattr(row, field_name, None) not in (None, "") for row in rows)
        )

    return Holdings(
        datasets=tuple(names),
        fields_with_data=populated,
        row_counts=counts,
        period_start=case.tax_period_from if case else None,
        period_end=case.tax_period_to if case else None,
        activities=activities,
        trades_in=await _trades_in(session, case_id),
        checksums=tuple(dataset.checksum for dataset in datasets if dataset.checksum),
    )


# -------------------------------------------------------------- model calls


async def _complete(
    llm: LLMService,
    template: prompts.PromptTemplate,
    *,
    case_ref: str,
    agent: str,
    fields: dict[str, Any],
    role: ModelRole = ModelRole.AUDIT_REASONING,
) -> dict[str, Any]:
    """One model call, returning parsed JSON.

    The stand-in adapter is refused rather than absorbed. A sweep that recorded
    every article as screened because a placeholder answered would be the exact
    false pass this module exists to prevent, and it would be invisible.

    The role is the caller's because the three stages are not the same kind of
    work. Screening an article and decomposing it into testable rules are
    judgement about what a provision requires; applying those rules to forty
    register lines is not, and it is eighty per cent of the calls.
    """
    from ..llm.reading import why_not_an_object
    from .investigator import StandInError

    result = await llm.complete(
        role=role,
        messages=template.render(case_id=case_ref, **fields),
        requires=requires(Capability.JSON_OUTPUT),
        json_output=True,
        context=CallContext(agent=agent, case_id=case_ref, prompt_version=template.version),
    )
    payload = parse_object(result.text)
    if payload is None:
        raise StandInError(
            f"The model configured for audit reasoning did not return a JSON object at the "
            f"{agent} stage of the regulatory sweep. Nothing was recorded as screened. "
            f"{why_not_an_object(result.text, result.finish_reason)}",
            stand_in=False,
        )
    if payload.get("stand_in"):
        raise StandInError(
            "No model was called - the offline stand-in adapter answered. The regulatory "
            "sweep needs a configured audit-reasoning model; no article was screened.",
            stand_in=True,
        )
    return payload


def _article_text(chunk: RegulatoryChunk) -> tuple[str, bool]:
    """One article as the screener sees it, whole, and whether it was cut.

    It used to be cut at 2,600 characters, and the implementing regulations
    average well above that - so relevance was routinely being decided from
    about two thirds of a provision. An article whose conditions sit in the part
    that was dropped gets screened on its opening recitals, and the verdict is
    recorded as though the article had been read.

    The cut that remains is a guard against a pathological outlier rather than a
    budget: at these sizes the cost of a whole article is a fraction of a penny,
    and the thing being bought is whether an obligation is noticed at all.
    """
    heading = f"{chunk.article_label or chunk.article_number}"
    title = f" - {chunk.article_title}" if chunk.article_title else ""
    body = chunk.text or ""
    truncated = len(body) > ARTICLE_CEILING
    if truncated:
        body = body[:ARTICLE_CEILING]
    return (
        f"[{chunk.citation_id}] {chunk.document_code} Article {heading}{title}\n{body}",
        truncated,
    )


def reusable(stored: Coverage | None, premise: str, holds: frozenset[str]) -> bool:
    """Whether a verdict stands without being asked again.

    Three kinds of answer, and each depends on something different.

    **An article that imposes no obligation** - a definition, a power conferred
    on the Authority, procedure between other parties - was judged on the
    article alone. No document anybody uploads makes a definition testable, and
    no change of taxpayer does either, so it is never asked twice.

    **A testable verdict** says this file holds something the obligation could
    be tested against. Uploading another document cannot take that away, so it
    stands while nothing has been *removed*. Only a file that shrank or was
    replaced can make it wrong.

    **An untestable verdict** says the opposite: it imposes something, and
    nothing held can confirm or deny it. That is precisely what a new document
    flips, so it stands only while nothing has *arrived*.

    The two run in opposite directions and that is the whole of the fix. The
    verdict used to turn on one digest of the entire file, so any upload
    invalidated both - and a case that gained a bank statement paid to screen,
    examine and re-read all 132 articles to reach the same answer about the
    131 the bank statement had nothing to do with. Eight minutes, on the normal
    workflow of uploading a document and running a round.

    Both are read against an unchanged premise, which is checked first. Who the
    taxpayer is moves a verdict either way: an article about financial services
    weighed against a construction company is a different question from the same
    article weighed against a bank, and neither answer is evidence about the
    other.

    A verdict with nothing recorded about what it rested on is re-screened. It
    cannot be carried forward when what it stood on is unknown, and that covers
    every row written before this was stored.
    """
    if stored is None or stored.verdict is Verdict.NOT_SCREENED:
        return False
    if stored.verdict is Verdict.NO_OBLIGATION:
        return True
    if not stored.premise or stored.holds is None:
        return False
    if stored.premise != premise:
        return False
    if stored.verdict is Verdict.TESTABLE:
        return stored.holds <= holds
    return holds <= stored.holds


async def screen(
    llm: LLMService,
    case_ref: str,
    articles: Sequence[RegulatoryChunk],
    held: Holdings,
    previous: dict[str, Coverage] | None = None,
) -> dict[str, Coverage]:
    """Every article, judged against what the file contains.

    Batched, and each batch's verdicts are matched back by citation identifier
    rather than by position: a model that returns nine verdicts for eight
    articles must not shift the tenth article's answer onto the ninth.

    An article whose last verdict still stands is not asked about again. On a
    second round where nothing was uploaded that is the whole corpus, and the
    pass costs nothing - which is what lets this run on every round instead of
    waiting behind a button. Where a document *was* uploaded it is the articles
    the document could not have changed, which :func:`reusable` decides.
    """
    period = _period(held)
    premise = held.premise()
    holds = held.holds()
    carried = previous or {}

    out: dict[str, Coverage] = {}
    pending: list[RegulatoryChunk] = []
    for chunk in articles:
        stored = carried.get(chunk.citation_id)
        if reusable(stored, premise, holds):
            # Carried with what it was reached against, not with what it is
            # being carried into. Re-stamping it here would make a verdict
            # from three rounds ago look as though it had been asked today,
            # and the next round would carry it forward on that.
            kept = replace(stored, carried_forward=True)
            out[chunk.citation_id] = kept
            continue
        out[chunk.citation_id] = Coverage(
            citation_id=chunk.citation_id,
            article_number=chunk.article_number,
            article_title=chunk.article_title,
            document_code=chunk.document_code,
            premise=premise,
            holds=holds,
        )
        pending.append(chunk)

    articles = pending
    batches = [articles[start : start + SCREEN_BATCH] for start in range(0, len(articles), SCREEN_BATCH)]
    jobs = []
    for batch in batches:
        rendered = []
        for chunk in batch:
            text, truncated = _article_text(chunk)
            rendered.append(text)
            out[chunk.citation_id].truncated = truncated
        jobs.append(
            _complete(
                llm,
                prompts.ARTICLE_SCREENING,
                case_ref=case_ref,
                agent="sweep-screening",
                fields={
                    "period": period,
                    "holdings": held.describe(),
                    "articles": "\n\n".join(rendered),
                },
            )
        )

    # No batch's verdicts depend on another's, so they are waited on together.
    for batch, payload in zip(batches, await _in_parallel(jobs), strict=True):
        known = {chunk.citation_id for chunk in batch}
        for entry in payload.get("articles", []):
            if not isinstance(entry, dict):
                continue
            citation = str(entry.get("citation_id", "")).strip()
            # A citation the batch did not contain is a model reaching for an
            # identifier. Dropped, exactly as the answering layer drops one.
            if citation not in known:
                continue
            record = out[citation]
            try:
                record.verdict = Verdict(str(entry.get("verdict", "")).strip().upper())
            except ValueError:
                continue
            record.obligation = str(entry.get("obligation", "")).strip()
            record.reason = str(entry.get("reason", "")).strip()
    return out


async def examine(
    llm: LLMService, case_ref: str, chunk: RegulatoryChunk, record: Coverage, held: Holdings
) -> list[Examination]:
    """Every rule this article states, and how each would be tested.

    A list because an article is rarely one rule. Article-level examination
    returned a single criteria, so an article stating four requirements was
    tested on whichever one the model wrote down first and recorded as
    examined - and the other three were never looked at, invisibly.

    Capped, because each rule costs a full classification pass over the
    register and a model asked to decompose will decompose. An article that
    genuinely carries more than the cap has its remainder reported as unread
    rather than silently dropped.
    """
    text, _ = _article_text(chunk)
    payload = await _complete(
        llm,
        prompts.ARTICLE_EXAMINATION,
        case_ref=case_ref,
        agent="sweep-examination",
        fields={"period": _period(held), "holdings": held.describe(), "article": text},
    )

    raw = payload.get("provisions")
    if not isinstance(raw, list):
        return []

    if len(raw) > MAX_PROVISIONS:
        # Said out loud on the article\'s own record. An article cut at the cap
        # and one that stated exactly four rules look identical afterwards, and
        # only one of them was read to the end.
        record.reason = (
            f"{record.reason} This article states {len(raw)} separate rules; the first "
            f"{MAX_PROVISIONS} were examined and the rest were not."
        ).strip()

    out: list[Examination] = []
    for entry in raw[:MAX_PROVISIONS]:
        if not isinstance(entry, dict):
            continue
        try:
            method = Method(str(entry.get("method", "")).strip().upper())
        except ValueError:
            # A rule with no usable method is dropped rather than guessed at.
            # The others in the same article stand: one unreadable entry is not
            # a reason to stop examining the article.
            continue
        facts = entry.get("disqualifying_facts")
        out.append(
            Examination(
                method=method,
                rule=str(entry.get("rule", "")).strip(),
                dataset=str(entry.get("dataset", "")).strip().upper(),
                criteria=str(entry.get("criteria", "")).strip(),
                disqualifying_facts=(
                    tuple(str(f) for f in facts if str(f).strip()) if isinstance(facts, list) else ()
                ),
                what_would_settle_it=str(entry.get("what_would_settle_it", "")).strip(),
            )
        )
    return out


def _period(held: Holdings) -> str:
    if held.period_start and held.period_end:
        return f"{held.period_start.isoformat()} to {held.period_end.isoformat()}"
    return "not stated"


# ------------------------------------------------------------- reading rows

#: Words that carry grammar rather than subject, in the two languages a KSA
#: register arrives in. Kept out of the match because a criteria phrase and
#: every line in the file share them, so including them would rank the whole
#: register equally and the selection would be the file order again.
#:
#: This is a list about syntax, not about meaning. Nothing here decides what a
#: purchase *is* - that is the classifier's, over the lines this function
#: chooses to show it.
_GRAMMAR = frozenset(
    """
    the a an and or of for to in on at by with from that this those these is are was were be been
    any all other such which where when whether not no nor than then them they it its as into per
    """.split()
    + """
    في من على الى إلى عن مع او أو و ال هذا هذه ذلك التي الذي كل اي أي غير ما لا
    """.split()
)

#: The share of the reading budget kept for lines the criteria did not match.
#: Without it the pass would only ever confirm what a word match already found,
#: and a provision reaches lines whose description never uses the provision's
#: own words - which is the whole reason a model reads them rather than a
#: regular expression. CLAUDE.md rule 1: a closed vocabulary must leave room
#: for what it cannot close over.
UNMATCHED_SHARE = Decimal("0.35")


def _terms(*phrases: str) -> frozenset[str]:
    """Content words from the provision's own criteria, folded for matching."""
    found: set[str] = set()
    for phrase in phrases:
        for word in re.split(r"[^\w\u0600-\u06ff]+", fold((phrase or "").lower())):
            if len(word) >= 3 and word not in _GRAMMAR and not word.isdigit():
                found.add(word)
    return frozenset(found)


def _spread(rows: list, budget: int) -> list:
    """An even slice across the whole population, rather than its first rows.

    Systematic rather than random so the same file reads the same way twice,
    and even rather than value-weighted because what a provision reaches is not
    a function of what it cost: an entertainment invoice is usually small, and
    ranking by value would read past it every time.
    """
    if budget <= 0 or not rows:
        return []
    if len(rows) <= budget:
        return list(rows)
    step = len(rows) / budget
    return [rows[int(i * step)] for i in range(budget)]


def choose(lines: list[Line], criteria: str, rule: str, budget: int = MAX_LINES) -> tuple[list[Line], int]:
    """Which lines the classifier sees, and how many of them the criteria named.

    Reading the first six hundred rows of a register tests the front of a file
    rather than the taxpayer: a provision about hospitality finds nothing when
    the hospitality is invoiced in November and the ceiling stops in March.

    So the budget is spent on the lines most likely to engage the provision -
    ranked by how much of the provision's own criteria their description
    carries - and a third of it is deliberately kept for lines the criteria did
    not match, spread evenly across the file. The first half finds what the
    words predict; the second is what lets the classifier find what they did
    not.
    """
    if len(lines) <= budget:
        return list(lines), 0

    wanted = _terms(criteria, rule)
    if not wanted:
        return _spread(lines, budget), 0

    scored: list[tuple[int, int, Line]] = []
    for position, line in enumerate(lines):
        words = _terms(line.description, line.counterparty)
        hits = len(words & wanted)
        if hits:
            # Position breaks ties, so the same file always reads the same way.
            scored.append((-hits, position, line))
    scored.sort()

    keep_unmatched = int(Decimal(budget) * UNMATCHED_SHARE)
    matched = [entry[2] for entry in scored[: budget - keep_unmatched]]
    chosen = {id(line) for line in matched}
    rest = [line for line in lines if id(line) not in chosen]
    picked = matched + _spread(rest, budget - len(matched))
    # Back into file order, because an auditor reading the verdicts alongside
    # the register should not have to reorder them.
    order = {id(line): position for position, line in enumerate(lines)}
    picked.sort(key=lambda line: order[id(line)])
    return picked, len(scored)


async def lines_of(
    session: AsyncSession, case_id: uuid.UUID, dataset_kind: DatasetKind
) -> tuple[list[Line], int]:
    """The register's lines, stripped of everything the classifier must not see.

    Public because the trial that puts an authored check to a real file has to
    be able to say what a criteria pass *would* be put to - how many rows carry
    a description at all, and how many distinct wordings they come to - without
    running one and writing readings against a live case for a check nobody has
    approved yet.

    Amounts are withheld. What a line *is* does not depend on what it cost, and
    a model shown the money will reach for it - both in its reasoning, which
    would make the classification depend on value, and in its output, which
    CLAUDE.md rule 3 puts in Python. The second element is the full population,
    so a truncated read reports as truncated.
    """
    dataset = await session.scalar(
        select(Dataset).where(
            Dataset.case_id == case_id,
            Dataset.kind == dataset_kind,
            Dataset.is_current.is_(True),
        )
    )
    if dataset is None:
        return [], 0

    model, read = _READABLE[dataset_kind]
    rows = (
        (
            await session.execute(
                select(model).where(model.dataset_id == dataset.id).order_by(model.row_number)
            )
        )
        .scalars()
        .all()
    )
    population = len(rows)
    lines = []
    for row in rows:
        built = read(row)
        # A line with nothing to read says nothing a classifier could judge. It
        # is left out of the pass and counted in the population, so the share
        # that could not be assessed includes it rather than hiding it.
        if built.description:
            lines.append(built)
    # Every described line, not the first MAX_LINES of them. Which ones a given
    # provision reads is that provision's question, and select() answers it.
    return lines, population


def _from_register(row: RegisterRow) -> Line:
    return Line(
        row_id=row.id,
        ref=row.invoice_number or f"row {row.row_number}",
        counterparty=row.counterparty_name or "",
        description=(row.description or "").strip(),
    )


def _from_bank(row: BankLine) -> Line:
    """A bank narrative is a description, and nothing was reading it.

    The line the statement carries is what an auditor reads to tell a customer
    receipt from a transfer between the taxpayer's own accounts, and a
    provision about either could never reach it while this only read registers.
    """
    return Line(
        row_id=row.id,
        ref=f"row {row.row_number}",
        counterparty=(row.counterparty_ref or "").strip(),
        description=(row.description or "").strip(),
    )


def _from_customs(row: CustomsDeclarationLine) -> Line:
    return Line(
        row_id=row.id,
        ref=row.declaration_number or row.provisional_number or f"row {row.row_number}",
        counterparty=(row.trader_name or "").strip(),
        description=(row.description or "").strip(),
    )


def _from_ledger(row: LedgerAccount) -> Line:
    """An account's name is the only description a trial balance carries.

    The code travels as the reference so a reading can be pointed at an
    account, and the name is what the criteria are applied to.
    """
    return Line(
        row_id=row.id,
        ref=row.gl_account_code or f"row {row.row_number}",
        counterparty="",
        description=(row.account_name or "").strip(),
    )


#: Which table holds a document's rows, and how one of them reads as a line.
#: Registers were the whole of this for a long time, which meant a provision
#: about what money moved or what crossed the border had nothing to be applied
#: to however clearly the article described it.
_READABLE = {
    DatasetKind.SALES_REGISTER: (RegisterRow, _from_register),
    DatasetKind.PURCHASE_REGISTER: (RegisterRow, _from_register),
    DatasetKind.TAXPAYER_IMPORTS: (RegisterRow, _from_register),
    DatasetKind.TAXPAYER_EXPORTS: (RegisterRow, _from_register),
    DatasetKind.EXEMPT_PURCHASES: (RegisterRow, _from_register),
    DatasetKind.REVERSE_CHARGE_PURCHASES: (RegisterRow, _from_register),
    DatasetKind.BANK_STATEMENT: (BankLine, _from_bank),
    DatasetKind.CUSTOMS_IMPORT: (CustomsDeclarationLine, _from_customs),
    DatasetKind.CUSTOMS_EXPORT: (CustomsDeclarationLine, _from_customs),
    DatasetKind.TRIAL_BALANCE: (LedgerAccount, _from_ledger),
}

#: The documents a line-reading pass can draw rows from at all.
#:
#: Public because something other than this module now has to be able to say
#: that a document cannot be read that way. The regulatory entrance never
#: needed to: an article whose rows were unreachable was simply not screened as
#: testable against the file. An auditor who has written a rule is owed the
#: reason, and a second list of these kinds written where the answer is given
#: would drift the moment a reader is added here.
READS_AS_LINES: frozenset[DatasetKind] = frozenset(_READABLE)


#: Columns whose total is tax rather than consideration. Where a measurable
#: rule sums one of these, what it measured *is* the tax at stake and is
#: reported as such; where it sums anything else, the tax effect is not known
#: from the measurement alone and is left at zero rather than guessed.
_TAX_COLUMNS = frozenset({ProbeField.VAT_CHARGED, ProbeField.IMPORT_VAT, ProbeField.NON_RECOVERABLE_AMOUNT})


async def _measure_rule(
    session: AsyncSession,
    case_id: uuid.UUID,
    chunk: RegulatoryChunk,
    record: Coverage,
    plan: Examination,
) -> Candidate | str:
    """A rule that turns on a quantity, answered by the engine.

    Returns the candidate, or a sentence saying why nothing was measured. The
    sentence matters as much as the candidate: a rule that could not be tested
    and a rule that was tested and found nothing must never look the same, and
    this is the only place that distinction is made for the measurable half.

    Three ways it declines, and each is a different thing to tell an auditor:

        no spec        the examiner said the rule was measurable and did not
                       say how. Nothing to run
        bad spec       the spec names a column the document does not carry, or
                       is malformed. Refused by the parser before anything runs
        no document    the spec is sound and the case does not hold the file.
                       This is the one an auditor can act on, by asking for it
    """
    if not plan.measure:
        return "the rule was called measurable and no measurement was given."

    payload = {**plan.measure, "key": f"art-{chunk.article_number or 'x'}-{abs(hash(plan.rule)) % 9973}"}
    payload.setdefault("title", plan.rule or chunk.article_title or "Regulatory measurement")
    payload.setdefault("question", plan.criteria)
    payload.setdefault("rationale", record.obligation)
    try:
        probe = Probe.from_json(payload)
    except SpecError as error:
        return f"the measurement proposed could not be run against this case ({error})."

    ctx = await build_rule_context(session, case_id)
    result = probe_engine.execute(probe, ctx)
    if result.status is ProbeStatus.NOT_RUN:
        return result.skipped_reason or "the document this measurement needs is not on the case."

    candidate = Candidate(
        citation_id=chunk.citation_id,
        article_number=chunk.article_number,
        article_title=chunk.article_title,
        document_code=chunk.document_code,
        obligation=record.obligation,
        rule=plan.rule,
        criteria=plan.criteria,
        dataset=probe.dataset.value,
        population=result.rows_evaluated,
        lines_examined=result.rows_evaluated,
        what_would_settle_it=plan.what_would_settle_it,
        disqualifying_facts=plan.disqualifying_facts,
        measurement=f"{probe.describe()} - {result.summary}",
        measured=result.measured,
        probe_key=probe.key,
        amount=result.amount_matched or Decimal("0.00"),
    )
    if probe.measure in _TAX_COLUMNS and result.amount_matched is not None:
        candidate.vat_at_risk = result.amount_matched
    return candidate


@dataclass(slots=True)
class Examination:
    """How one *rule* within an article would be tested against this file.

    One article commonly states several requirements, each turning on different
    facts and each carrying its own exceptions. They are examined separately
    because collapsing them is how a requirement an article also imposes goes
    unexamined while the article is recorded as read - and because an entry
    applied with another rule's exceptions produces findings that are wrong.
    """

    method: Method
    #: Which of the article's requirements this is, in the article's terms.
    #: Empty on an article that really does state only one.
    rule: str = ""
    dataset: str = ""
    criteria: str = ""
    disqualifying_facts: tuple[str, ...] = ()
    what_would_settle_it: str = ""
    #: For MEASURE: the probe spec the platform executes. A proposal, and
    #: nothing more - it is parsed against the documents actually held, and one
    #: that names a column the file does not carry is refused rather than run.
    measure: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Reading:
    """One provision's lines, gathered before anything is asked of a model.

    The sweep's third stage was one loop that fetched the lines, called the
    model and wrote the result, a provision at a time. Splitting it so the
    calls can run together needs somewhere to hold what the fetch produced
    until the answer comes back, and that is all this is.

    ``order`` is the position the candidate would have had in a single pass.
    Carried so that reordering the work does not reorder the output: two
    candidates of equal value still come back in the order the articles state
    them.
    """

    order: int
    record: Coverage
    chunk: RegulatoryChunk
    plan: Examination
    #: The article and rule, as a finding names them.
    named: str
    lines: Sequence[Line]
    #: How many of the register's lines carried a description at all, against
    #: how many of those this provision chose to read.
    described: int
    matched: int
    #: Every row of the register, including the ones describing nothing.
    population: int


async def classify(
    llm: LLMService,
    case_ref: str,
    chunk: RegulatoryChunk,
    record: Coverage,
    plan: Examination,
    lines: Sequence[Line],
    held: Holdings,
) -> list[LineVerdict]:
    """One article's criteria, applied to the lines.

    The regulatory entrance to :func:`apply_criteria`. It supplies the article's
    citation, obligation and criteria; a rule supplies its own and reaches the
    same code.
    """
    return await apply_criteria(
        llm,
        case_ref,
        Criteria(
            label=chunk.citation_id,
            obligation=record.obligation or "",
            criteria=plan.criteria,
            disqualifying=plan.disqualifying_facts,
        ),
        lines,
        held.activities,
    )


#: What a line is called on the wire, and the one part of this exchange a model
#: may not paraphrase: the tag goes out with the line and has to come back on
#: the answer, or the answer is about nothing and is dropped.
#:
#: Positional and opaque on purpose. It used to be the caller's own reference,
#: which for a register read once per distinct wording *is the wording* - so the
#: model was shown ``<narrative> |  | <narrative>``, the same sentence twice
#: with an empty column between, and asked to copy one of them back exactly. A
#: model that collapsed a double space, restored the capitals the key had folded
#: away, or answered with the second column instead of the first lost the line;
#: and a register written in Arabic asked it to retype a sentence of Arabic
#: character for character, sixty-five times, for the answers to be usable at
#: all. Every line lost that way is reported as a description nobody could read,
#: which is a statement about the register and was in fact one about the join.
_TAG = "L{0}"


def _tagged(batch: Sequence[Line]) -> dict[str, Line]:
    """This batch by the tag it is sent under."""
    return {_TAG.format(index): line for index, line in enumerate(batch, start=1)}


def _folded(text: str) -> str:
    """One narrative in the form two of them are compared in.

    The same folding the readings are keyed by, kept here rather than imported:
    ``app.ai`` is underneath ``app.investigation``, not beside it, and a
    classifier that imported the investigation to compare two strings would
    have the layering the other way round.
    """
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _entries(payload: Any) -> list[dict[str, Any]]:
    """The per-line objects, however the model wrapped them.

    ``{"lines": [...]}`` is what is asked for. A bare array and a single object
    are the two ways the envelope comes back wrong, and both carry the answer.
    Reading only the asked-for shape reports a model that answered as one that
    did not - and from the outside those two look identical, which is the whole
    reason this function counts rather than shrugs.
    """
    found = payload.get("lines") if isinstance(payload, dict) else payload
    if isinstance(found, dict):
        found = [found]
    if not isinstance(found, list):
        found = [payload] if isinstance(payload, dict) and "ref" in payload else []
    return [entry for entry in found if isinstance(entry, dict)]


def _resolve(given: str, tags: dict[str, Line], described: dict[str, Line]) -> Line | None:
    """The line an answer is about, from whatever the model put in ``ref``.

    The tag first, with punctuation and case allowed, because ``[L3]``, ``l3``
    and ``L3`` are one answer. Then the description, because a model that
    ignored the tag and copied the narrative back has still said which line it
    means, and discarding that would be losing a reading the model got right
    over the label on its envelope. The fallback is only offered where the
    wording is unique within the batch - two rows describing the same thing
    cannot be told apart by their description, and guessing which one was meant
    would attach a verdict to a row nobody read.
    """
    tag = re.sub(r"[^0-9A-Za-z]", "", given or "").upper()
    if tag in tags:
        return tags[tag]
    return described.get(_folded(given))


@dataclass(slots=True)
class _Tally:
    """What a pass got back, as against what it could use.

    Kept because "the model returned nothing" and "the model returned sixty-five
    answers and not one of them named a line we sent" arrive as the same empty
    result and send an operator to different places. Reporting the first for the
    second means going to look at a gateway that is working perfectly.
    """

    entries: int = 0
    matched: int = 0
    #: Answers naming a reference no line was sent under.
    unmatched: int = 0
    #: Answers whose label was not one of the four the question allows.
    unlabelled: int = 0
    #: Batches whose answer could not be read as an object at all.
    unreadable: int = 0
    #: Batches sent.
    batches: int = 0
    #: The first unreadable batch's reason, kept for a caller that runs out of
    #: retries and has to say what came back.
    error: Exception | None = None

    def add(self, other: _Tally) -> None:
        self.entries += other.entries
        self.matched += other.matched
        self.unmatched += other.unmatched
        self.unlabelled += other.unlabelled
        self.unreadable += other.unreadable
        self.batches += other.batches
        self.error = self.error or other.error


async def _attempted(job: Awaitable[dict[str, Any]]) -> dict[str, Any] | Exception:
    """One batch's answer, or the reason there is none.

    A batch that came back unreadable costs that batch. It used to cost the
    whole pass and both retries with it: the calls run under one ``gather``, so
    the first unreadable answer discarded its siblings' results and raised
    straight past the retry loop - and a single bad batch out of two could
    leave sixty-five descriptions unread while reporting that the model had
    answered none of them.

    A stand-in is re-raised rather than collected. No model at all is not a
    batch that failed, and absorbing it here would turn "nothing was connected"
    into "the register could not be read" - the false pass rule 2 of this
    codebase exists to prevent, one layer down.
    """
    from .investigator import StandInError

    try:
        return await job
    except StandInError as error:
        if error.stand_in:
            raise
        return error


async def _one_pass(
    llm: LLMService,
    case_ref: str,
    asking: Criteria,
    lines: Sequence[Line],
    trades: str,
    size: int,
    tally: _Tally | None = None,
) -> dict[str, LineVerdict]:
    """One sweep over these lines at this batch size, keyed by reference.

    Returns only what came back. A line the model did not answer is simply
    absent, which is what lets the caller tell "nobody answered this" apart
    from "the description does not say enough" - two facts that arrived as one
    sentence for as long as a miss was written straight out as UNCLEAR.
    """
    declared = set(asking.keys)
    limbs = set(asking.limb_keys)
    batches = [lines[start : start + size] for start in range(0, len(lines), size)]
    tagged = [_tagged(batch) for batch in batches]
    payloads = await _in_parallel(
        [
            _attempted(
                _complete(
                    llm,
                    prompts.LINE_CLASSIFICATION,
                    case_ref=case_ref,
                    agent="sweep-classification",
                    fields={
                        "citation": asking.label,
                        "obligation": asking.obligation or "(not stated)",
                        "criteria": asking.criteria,
                        # The limbs, in the same shape as the disqualifiers below
                        # and for the same reason: a name in brackets is what the
                        # verdict is checked against, and grouping on whatever
                        # wording came back instead gives three headings for one
                        # thing. Absent where a question has one test - and said so
                        # out loud, because a blank section reads as an omission.
                        "engaging": "\n".join(
                            f"- [{limb.key}] {limb.fact}" if limb.key else f"- {limb.fact}"
                            for limb in asking.limbs
                        )
                        or "(the criteria above have one limb - leave engaged_under empty)",
                        # Named facts carry their name, so a verdict can say which
                        # one applied rather than leaving the caller to group on
                        # whatever wording came back. Unnamed ones read as before.
                        "disqualifying": "\n".join(
                            f"- [{fact.key}] {fact.fact}" if fact.key else f"- {fact.fact}"
                            for fact in asking.exceptions
                        )
                        or "(none stated)",
                        # Said explicitly when there are none. "(none stated)" and
                        # an absent section read differently: the first tells the
                        # reader nothing is established, so a line turning on one
                        # of these facts is undecidable; the second leaves them to
                        # assume.
                        "established": "\n".join(f"- {f}" for f in asking.established)
                        or "(nothing established - a line turning on one of these facts is UNCLEAR)",
                        "activities": trades,
                        "lines": "\n".join(
                            f"{tag} | {line.counterparty} | {line.description}" for tag, line in tags.items()
                        ),
                    },
                    # The one stage that is not judgement about an audit: criteria
                    # somebody else wrote, applied to forty short strings with the
                    # amounts already taken out. It is eighty per cent of a sweep's
                    # calls and the largest phase of a round, and on a reasoning
                    # model most of each call is spent thinking about a line that
                    # says "stationery".
                    role=ModelRole.CLASSIFICATION,
                )
            )
            for tags in tagged
        ]
    )

    # One batch's labels never depend on another's - a line is read against the
    # criteria it was sent with, not against its neighbours. The tags are a
    # batch's own, so each payload is decoded against the batch it answers.
    found: dict[str, LineVerdict] = {}
    failed = [payload for payload in payloads if isinstance(payload, Exception)]
    if tally is not None:
        tally.batches = len(tagged)
        tally.unreadable = len(failed)
        tally.error = failed[0] if failed else None
    for tags, payload in zip(tagged, payloads, strict=True):
        if isinstance(payload, Exception):
            continue
        # The description as a way back to a line, offered only where it is
        # unique in the batch. Two rows describing the same purchase are one
        # wording and cannot be told apart by it.
        seen: dict[str, int] = {}
        for line in tags.values():
            seen[_folded(line.description)] = seen.get(_folded(line.description), 0) + 1
        described = {
            _folded(line.description): line for line in tags.values() if seen[_folded(line.description)] == 1
        }
        for entry in _entries(payload):
            if tally is not None:
                tally.entries += 1
            line = _resolve(str(entry.get("ref", "")), tags, described)
            if line is None:
                if tally is not None:
                    tally.unmatched += 1
                continue
            if line.ref in found:
                continue
            try:
                label = Label(str(entry.get("label", "")).strip().upper())
            except ValueError:
                if tally is not None:
                    tally.unlabelled += 1
                continue
            # Nothing the model invented survives. A name outside the ones the
            # question declared is dropped, and the line keeps its label with
            # no category - which reports as an exclusion nobody has filed
            # rather than as one under a heading that does not exist.
            named = str(entry.get("excluded_under", "") or "").strip().upper()
            # The same on the other side of the answer, with one addition: a
            # limb is only meaningful on a line that engaged. A limb returned
            # beside NOT_ENGAGED or UNCLEAR is a contradiction the model made,
            # and storing it would put a row into an Article 50 group that the
            # same verdict says Article 50 does not reach.
            engaged = str(entry.get("engaged_under", "") or "").strip().upper()
            if tally is not None:
                tally.matched += 1
            # Keyed by the reference the *caller* sent, never by what came back:
            # the tag is this exchange's business and the caller's reference is
            # what its verdict has to be findable under.
            found[line.ref] = LineVerdict(
                row_id=line.row_id,
                ref=line.ref,
                label=label,
                reason=str(entry.get("reason", "")).strip(),
                account_reference=str(entry.get("names_account", "") or "").strip(),
                counterparty_name=str(entry.get("names_counterparty", "") or "").strip(),
                disqualifier=named if named in declared else "",
                engaged_under=(engaged if label is Label.ENGAGES and engaged in limbs else ""),
            )
    return found


def _why_unanswered(tally: _Tally) -> str:
    """Why these lines have no reading, in the terms of what came back.

    Rule 2 of this codebase in one string: a check that did not look never
    reports a pass, and a line nobody answered must say what stopped the answer
    rather than borrow the wording of a description that did not say enough.
    """
    if tally.unreadable:
        return (
            f"No classification was returned for this line, after asking again. "
            f"{tally.unreadable} of the {tally.batches} batch(es) sent came back in a shape "
            f"that could not be read, so the lines in them were never assessed."
        )
    if not tally.entries:
        return (
            "No classification was returned for this line, after asking again at a quarter "
            "of the batch size and again at a quarter of that. The model answered, but its "
            "answer carried no per-line verdicts at all."
        )
    if not tally.matched:
        return (
            f"No classification was returned for this line, after asking again. The model "
            f"returned {tally.entries} verdict(s), and none of them named a line that was "
            f"sent - so nothing could be applied to any row. This is a fault in the exchange "
            f"with the model, not a property of the register."
        )
    if tally.unmatched:
        return (
            f"No classification was returned for this line, after asking again. Of the "
            f"{tally.entries} verdict(s) the model returned, {tally.unmatched} named a line "
            f"that was not sent and could not be applied."
        )
    if tally.unlabelled:
        return (
            f"No classification was returned for this line, after asking again. "
            f"{tally.unlabelled} of the {tally.entries} verdict(s) returned carried no label "
            f"the question allows."
        )
    return "No classification was returned for this line, after asking again."


async def apply_criteria(
    llm: LLMService,
    case_ref: str,
    asking: Criteria,
    lines: Sequence[Line],
    activities: Sequence[str] = (),
) -> list[LineVerdict]:
    """Criteria applied to the lines, in batches, asking again for the misses.

    Verdicts are matched back by the tag the line was sent under - a short
    positional token, not the caller's own reference, because the caller's
    reference may be a whole narrative and a model asked to retype one of those
    exactly will sooner or later not. A model that renames, reorders or invents
    a tag loses that line rather than having its answer applied to a neighbour:
    an unmatched verdict is dropped and the line stays unassessed, which is
    true. What is no longer true is that such a loss reads as a register nobody
    could describe; :func:`_why_unanswered` says which of the three it was.

    **A line that came back with nothing is asked again, smaller.** Thirty of
    sixty-seven Arabic purchase descriptions returned no entry at all, and each
    was written out as UNCLEAR - which says the description does not say enough
    to decide. It says plenty; the answer overran the response and the tail of
    the batch was lost. Reported as undecidable it reads as a thin register and
    an auditor has nothing to do about it, so it is re-asked at a fraction of
    the batch size, which is the one thing that addresses the actual cause.

    The retries are bounded and what survives them is still reported, because a
    model that answers nothing must not be asked forever and a line nobody ever
    answered must not be quietly dropped. ``answered`` on the verdict carries
    which of the two happened.
    """
    trades = ", ".join(activities) if activities else "not recorded on this case"
    verdicts: dict[str, LineVerdict] = {}
    outstanding = list(lines)
    size = LINE_BATCH
    tally = _Tally()

    for attempt in range(RETRY_PASSES + 1):
        if not outstanding:
            break
        if attempt:
            # A quarter of the previous size, floor of one. The cause is a
            # response that did not fit, so the answer is fewer lines per call
            # rather than the same call again - a retry at the same size
            # reproduces the same overrun and costs another round trip.
            size = max(1, size // 4)
        pass_tally = _Tally()
        verdicts |= await _one_pass(llm, case_ref, asking, outstanding, trades, size, pass_tally)
        tally.add(pass_tally)
        outstanding = [line for line in outstanding if line.ref not in verdicts]

    # What no pass ever answered. Unassessed, which is accurate - and marked as
    # unanswered rather than undecided, so a screen can say "nobody got an
    # answer for these" instead of "the file does not say".
    #
    # The reason says which of the three it was, because they send whoever reads
    # it to three different places: a model that wrote nothing, one that wrote
    # answers about lines nobody sent, and one that wrote answers with a label
    # outside the four. Told as one sentence they all read as an unreadable
    # register, and the register is the only one of the three that is innocent.
    # Nothing matched anywhere and every batch came back unreadable: this is a
    # model that cannot answer this question in this shape, not a register
    # nobody could describe, and the caller reports the two differently. Raised
    # only now, because an unreadable answer is the overrun the smaller retry
    # exists to cure - raising on the first one skipped the cure.
    if tally.batches and tally.unreadable == tally.batches and not tally.matched and tally.error:
        raise tally.error

    missed = _why_unanswered(tally)
    for line in outstanding:
        verdicts[line.ref] = LineVerdict(
            row_id=line.row_id,
            ref=line.ref,
            label=Label.UNCLEAR,
            reason=missed,
            answered=False,
        )

    # In the order the lines arrived, not the order the answers did.
    return [verdicts[line.ref] for line in lines if line.ref in verdicts]


def _register_money(rows: Sequence[object]) -> tuple[Decimal, Decimal, str]:
    return (
        quantise(sum((row.amount_excl_vat or Decimal(0) for row in rows), start=Decimal(0))),
        quantise(sum((row.vat_charged or Decimal(0) for row in rows), start=Decimal(0))),
        "amounts excluding VAT, with the VAT the register states beside them",
    )


def _customs_money(rows: Sequence[object]) -> tuple[Decimal, Decimal, str]:
    return (
        quantise(sum((row.customs_value or Decimal(0) for row in rows), start=Decimal(0))),
        quantise(sum((row.import_vat or Decimal(0) for row in rows), start=Decimal(0))),
        "the value customs assessed, with the VAT paid at the border beside it",
    )


def _bank_money(rows: Sequence[object]) -> tuple[Decimal, Decimal, str]:
    return (
        quantise(
            sum(
                (
                    abs((row.deposit_amount or Decimal(0)) - (row.withdrawal_amount or Decimal(0)))
                    for row in rows
                ),
                start=Decimal(0),
            )
        ),
        Decimal("0.00"),
        "the money that moved on each line. A bank statement states no VAT, so nothing here "
        "measures tax and the tax figure is not a measurement",
    )


def _account_money(rows: Sequence[object]) -> tuple[Decimal, Decimal, str]:
    """What a group of accounts moved by, each magnitude counted once.

    Magnitudes rather than a signed sum, because the accounts an article
    engages need not stand on the same side: a revenue credit and an expense
    debit both hold money, and adding them would net one against the other and
    report a population smaller than either.
    """
    total = Decimal(0)
    stated = False
    for row in rows:
        if row.states_movement:
            stated = True
            total += abs(row.period_movement)
            continue
        closing = (row.closing_debit or Decimal(0)) - (row.closing_credit or Decimal(0))
        opening = (row.opening_debit or Decimal(0)) - (row.opening_credit or Decimal(0))
        total += abs(closing - opening)
    basis = (
        "the period's movement on each account"
        if stated
        else "the change in each account's balance across the period"
    )
    return (
        quantise(total),
        Decimal("0.00"),
        f"{basis}. An account carries no VAT of its own, so nothing here measures tax and the "
        "tax figure is not a measurement",
    )


#: How each readable population states its money. Registers were the whole of
#: this, which meant a provision engaged against the books, the bank or the
#: border was valued by a query that matched none of its rows and reported its
#: exposure as zero - an answer indistinguishable from a population worth
#: nothing, on every article that reached past the two registers.
_VALUED: dict[DatasetKind, tuple[type, object]] = {
    DatasetKind.SALES_REGISTER: (RegisterRow, _register_money),
    DatasetKind.PURCHASE_REGISTER: (RegisterRow, _register_money),
    DatasetKind.TAXPAYER_IMPORTS: (RegisterRow, _register_money),
    DatasetKind.TAXPAYER_EXPORTS: (RegisterRow, _register_money),
    DatasetKind.EXEMPT_PURCHASES: (RegisterRow, _register_money),
    DatasetKind.REVERSE_CHARGE_PURCHASES: (RegisterRow, _register_money),
    DatasetKind.BANK_STATEMENT: (BankLine, _bank_money),
    DatasetKind.CUSTOMS_IMPORT: (CustomsDeclarationLine, _customs_money),
    DatasetKind.CUSTOMS_EXPORT: (CustomsDeclarationLine, _customs_money),
    DatasetKind.TRIAL_BALANCE: (LedgerAccount, _account_money),
}


async def quantify(session: AsyncSession, candidate: Candidate, verdicts: Sequence[LineVerdict]) -> Candidate:
    """The money, computed here, from the rows the classifier named.

    Read from whichever table the population came out of. The candidate already
    carries the dataset its plan named, so the rows are fetched from the model
    that holds them and summed by the columns that model states - never from
    anything the classifier returned, which saw descriptions with the amounts
    taken out.

    ``vat_at_risk`` is the VAT *recorded on the engaged lines*, not an
    assessment: one line may aggregate two supplies, and whether the deduction
    actually falls away turns on facts the register does not carry. Naming it
    for what it is keeps the claim no wider than what was tested. Where the
    population states no VAT at all - a bank statement, a trial balance - the
    figure is zero and ``valued_on`` says it was never measured, because a
    silent zero there reads as tax that was looked for and found to be nil.
    """
    candidate.engaged = [v for v in verdicts if v.label is Label.ENGAGES]
    candidate.excluded = [v for v in verdicts if v.label is Label.EXCLUDED]
    candidate.unclear = [v for v in verdicts if v.label is Label.UNCLEAR]
    candidate.lines_examined = len(verdicts)

    if not candidate.engaged:
        return candidate

    valued = _VALUED.get(_DATASETS.get(candidate.dataset))
    if valued is None:
        candidate.valued_on = (
            f"{candidate.dataset or 'the population'} was read for its descriptions and this "
            "engine holds no way to value its rows, so no amount is claimed."
        )
        return candidate

    model, money = valued
    rows = (
        (await session.execute(select(model).where(model.id.in_([v.row_id for v in candidate.engaged]))))
        .scalars()
        .all()
    )
    candidate.amount, candidate.vat_at_risk, candidate.valued_on = money(rows)
    return candidate


# ------------------------------------------------------------------- sweep


#: The documents a line-reading plan may name. Every one the platform parses
#: into rows carrying text: a provision about bank narratives or about what
#: crossed the border is as readable as one about an invoice line.
_DATASETS = {kind.value: kind for kind in _READABLE}


async def run(
    session: AsyncSession,
    llm: LLMService,
    *,
    case_id: uuid.UUID,
    case_ref: str,
    document_codes: tuple[str, ...] = (),
    only_articles: tuple[int, ...] = (),
    previous: dict[str, Coverage] | None = None,
    found_before: dict[str, list[Candidate]] | None = None,
) -> SweepResult:
    """Work the corpus against one case's file, article by article.

    ``only_articles`` narrows the sweep for a targeted re-run - an auditor
    asking "look at 50 again with the new register" - and never widens it. It
    does not change what any article means; it changes how many are read.

    ``previous`` is what the last sweep concluded and ``found_before`` is what
    it found, and they belong together. A verdict carried forward skips the
    examination and the reading, which is where its candidates came from, so a
    sweep given the verdicts without the candidates reports the article as
    examined and produces nothing from it - and since only the latest sweep is
    read, the question disappears off the case. Handed both, a carried verdict
    arrives with its findings intact.
    """
    result = SweepResult()
    held = await holdings(session, case_id)

    result.versions = await versioning.resolve(
        session,
        period_start=held.period_start,
        period_end=held.period_end,
        document_codes=document_codes,
    )
    result.notes.extend(result.versions.uncertainties)
    if not result.versions.version_ids:
        result.notes.append("No regulatory version was resolved for this period, so no article was screened.")
        return result

    articles = await indexing.whole_articles(session, result.versions.version_ids)
    if only_articles:
        articles = [a for a in articles if a.article_number in only_articles]
    if not articles:
        result.notes.append("The resolved versions contain no articles to screen.")
        return result

    records = await screen(llm, case_ref, articles, held, previous=previous)
    result.coverage = [records[a.citation_id] for a in articles]

    by_citation = {a.citation_id: a for a in articles}

    # How to test one article never depends on how another is tested, so every
    # testable article is worked out at the same time. The reading that follows
    # stays in order, because it is the stage that touches the database.
    # A verdict carried forward brings its deep analysis with it: re-reading
    # the same lines against the same article to reach the same answer is the
    # cost this exists to avoid. What re-runs is what the evidence changed.
    testable = [
        record
        for record in result.coverage
        if record.verdict is Verdict.TESTABLE and not record.carried_forward
    ]

    # And what the carried ones found, brought across with them. Skipping the
    # examination and the reading is the saving; producing nothing from the
    # article as a result was a bug, and a quiet one - the coverage row says
    # the article was examined and produced a candidate, and only the latest
    # sweep's candidates are ever read, so the question left the case without
    # anything recording that it had.
    kept = found_before or {}
    for record in result.coverage:
        if record.carried_forward:
            result.candidates.extend(kept.get(record.citation_id, ()))
    derived = await _in_parallel(
        [examine(llm, case_ref, by_citation[record.citation_id], record, held) for record in testable]
    )

    # Stage three, in three passes over the same work, because only the middle
    # one is a model call.
    #
    # It used to be one pass, and it was the round's whole cost. Every other
    # stage here runs twelve at a time; this one awaited a provision, waited out
    # its nineteen seconds and started the next - so thirty provisions was
    # twenty minutes where the same calls in one pool are four. The note on
    # CONCURRENCY has always described the parallel shape and counted the calls
    # as one pool; this is the stage that partitioned them.
    #
    # The split is what makes it safe. The session is touched in the first and
    # third passes only, both sequential and both in the articles' own order, so
    # the ordering the database work relies on is unchanged. What now runs at
    # once is the reading, which touches nothing.
    #
    # Each candidate keeps the position it would have had, so a sweep that
    # produces two of equal value still reports them in the order the articles
    # state them. Sorting by value alone would leave that to whichever pass
    # happened to finish first.
    readings: list[_Reading] = []
    placed: list[tuple[int, Candidate]] = []
    order = 0

    for record, plans in zip(testable, derived, strict=True):
        chunk = by_citation[record.citation_id]
        if not plans:
            record.reason = (record.reason or "") + " No examination could be derived, so nothing was tested."
            record.verdict = Verdict.NOT_TESTABLE
            continue
        record.provisions = len(plans)

        # Each rule the article states is worked on its own. An article that
        # carries four requirements produces up to four candidates, and the one
        # that cannot be tested is recorded as untested rather than absorbed
        # into a sibling that could be.
        for plan in plans:
            record.method = plan.method
            named = f"{chunk.citation_id} ({plan.rule})" if plan.rule else chunk.citation_id

            # A rule that turns on a quantity is Python's to answer, and for a
            # long time the comment here said exactly that while the next line
            # dropped it. The model proposes the question; the engine computes
            # it; a spec naming a column this case does not hold is refused and
            # recorded as awaiting evidence rather than answered wrongly.
            if plan.method is not Method.READ_LINES:
                measured = await _measure_rule(session, case_id, chunk, record, plan)
                if isinstance(measured, str):
                    record.reason = f"{record.reason} {named}: {measured}".strip()
                    continue
                record.candidate = True
                placed.append((order, measured))
                order += 1
                continue

            kind = _DATASETS.get(plan.dataset)
            if kind is None:
                record.reason = f"{record.reason} {named}: no readable register was named.".strip()
                continue

            described, population = await lines_of(session, case_id, kind)
            if not described:
                record.reason = (
                    f"{record.reason} {named}: {plan.dataset} holds no line descriptions, "
                    "so the criteria could not be applied."
                ).strip()
                continue

            # Which lines this provision reads is this provision's question.
            # Chosen rather than truncated: the first six hundred rows of a
            # register are an accident of how the file was sorted.
            lines, matched = choose(described, plan.criteria or "", plan.rule or "")
            readings.append(
                _Reading(
                    order=order,
                    record=record,
                    chunk=chunk,
                    plan=plan,
                    named=named,
                    lines=lines,
                    described=len(described),
                    matched=matched,
                    population=population,
                )
            )
            order += 1

    # The reading itself, all of it at once. This is the change.
    read = await _in_parallel(
        [classify(llm, case_ref, item.chunk, item.record, item.plan, item.lines, held) for item in readings]
    )

    for item, verdicts in zip(readings, read, strict=True):
        record, chunk, plan = item.record, item.chunk, item.plan
        candidate = Candidate(
            citation_id=chunk.citation_id,
            article_number=chunk.article_number,
            article_title=chunk.article_title,
            document_code=chunk.document_code,
            obligation=record.obligation,
            rule=plan.rule,
            criteria=plan.criteria,
            dataset=plan.dataset,
            population=item.population,
            what_would_settle_it=plan.what_would_settle_it,
            disqualifying_facts=plan.disqualifying_facts,
        )
        candidate = await quantify(session, candidate, verdicts)
        # Summed across the article's rules rather than overwritten: two
        # rules read the register twice, and reporting one pass would say
        # less was looked at than was.
        record.lines_examined += candidate.lines_examined
        record.lines_unclear += len(candidate.unclear)

        if item.described > len(item.lines):
            # What was read, how it was chosen, and what is therefore not
            # covered. A partial pass that does not say it is partial reads
            # as a clean article.
            note = (
                f"{item.named}: {len(item.lines)} of {item.described} described line(s) were read "
                f"(ceiling {MAX_LINES}), chosen against the provision's own criteria"
            )
            if item.matched:
                note += f", which {item.matched} line(s) matched"
            result.notes.append(f"{note}. The remainder is unassessed, not clean.")
        if item.population > item.described:
            result.notes.append(
                f"{item.named}: {item.population - item.described} line(s) of {item.population} carry no "
                "description and could not be classified either way."
            )
        if candidate.engaged:
            record.candidate = True
        placed.append((item.order, candidate))

    placed.sort(key=lambda pair: pair[0])
    result.candidates.extend(candidate for _, candidate in placed)

    result.candidates.sort(key=lambda c: c.vat_at_risk, reverse=True)
    return result
