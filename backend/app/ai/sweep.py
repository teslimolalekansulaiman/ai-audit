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

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import quantise
from ..investigation.enums import DatasetKind
from ..investigation.models import Dataset, RegisterRow
from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from ..models import AuditCase, Taxpayer
from ..rag import indexing, versioning
from ..rag.models import RegulatoryChunk
from . import prompts
from .parsing import parse_object

#: Articles per screening call. Small enough that each is read rather than
#: skimmed, large enough that a 79-article instrument is ten calls and not
#: seventy-nine. A batch that overflows the context silently truncates the
#: tail, which would report unscreened articles as screened.
SCREEN_BATCH = 8

#: Register lines per classification call, for the same reason.
LINE_BATCH = 40

#: Rules examined from one article. Each costs a full classification pass over
#: the register, and a model asked to decompose an article will decompose it -
#: so the cap is a cost control, and the remainder is reported rather than
#: dropped quietly.
MAX_PROVISIONS = 4

#: How much of one article's text goes into a screening batch. The whole
#: article where it fits; a screening decision does not usually need the last
#: sub-paragraph, and a truncated tail is marked so the record does not claim
#: the article was read entire.
SCREEN_CHARS = 2600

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


class Method(StrEnum):
    """How a testable article would be tested."""

    #: Turns on what the transactions are, which only descriptions can say.
    READ_LINES = "READ_LINES"
    #: Turns on a quantity, date, rate or threshold: Python can settle it.
    MEASURE = "MEASURE"


class Label(StrEnum):
    """What one line was taken to be, against one article's criteria."""

    ENGAGES = "ENGAGES"
    #: Reached by the criteria, but an exception the article states applies.
    EXCLUDED = "EXCLUDED"
    NOT_ENGAGED = "NOT_ENGAGED"
    #: The description does not say enough. Reported, never guessed.
    UNCLEAR = "UNCLEAR"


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

    def describe(self) -> str:
        if not self.datasets:
            return "Nothing has been uploaded to this case."
        lines = []
        for name in self.datasets:
            populated = ", ".join(self.fields_with_data.get(name, ())) or "no populated columns"
            lines.append(f"- {name}: {self.row_counts.get(name, 0)} rows; columns carrying data: {populated}")
        return "\n".join(lines)


@dataclass(slots=True)
class Line:
    """One register line, as the classifier receives it - without its money."""

    row_id: uuid.UUID
    ref: str
    counterparty: str
    description: str

    def as_prompt(self) -> dict:
        return {"ref": self.ref, "counterparty": self.counterparty, "description": self.description}


@dataclass(slots=True)
class LineVerdict:
    row_id: uuid.UUID
    ref: str
    label: Label
    reason: str


@dataclass(slots=True)
class Examination:
    """How one *rule* within an article would be tested against this file.

    One article commonly states several requirements, each turning on different
    facts and each carrying its own exceptions. They are examined separately
    because collapsing them is how a requirement an article also imposes goes
    unexamined while the article is recorded as read - and because an entry
    applied with another rule\'s exceptions produces findings that are wrong.
    """

    method: Method
    #: Which of the article\'s requirements this is, in the article\'s terms.
    #: Empty on an article that really does state only one.
    rule: str = ""
    dataset: str = ""
    criteria: str = ""
    disqualifying_facts: tuple[str, ...] = ()
    what_would_settle_it: str = ""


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
    what_would_settle_it: str = ""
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


async def holdings(session: AsyncSession, case_id: uuid.UUID) -> Holdings:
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
    )
    for dataset in datasets:
        name = dataset.kind.value
        names.append(name)
        counts[name] = dataset.row_count
        if dataset.kind not in (DatasetKind.SALES_REGISTER, DatasetKind.PURCHASE_REGISTER):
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
    )


# -------------------------------------------------------------- model calls


async def _complete(
    llm: LLMService,
    template: prompts.PromptTemplate,
    *,
    case_ref: str,
    agent: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """One model call, returning parsed JSON.

    The stand-in adapter is refused rather than absorbed. A sweep that recorded
    every article as screened because a placeholder answered would be the exact
    false pass this module exists to prevent, and it would be invisible.
    """
    from .investigator import StandInError

    result = await llm.complete(
        role=ModelRole.AUDIT_REASONING,
        messages=template.render(case_id=case_ref, **fields),
        requires=requires(Capability.JSON_OUTPUT),
        json_output=True,
        context=CallContext(agent=agent, case_id=case_ref, prompt_version=template.version),
    )
    payload = parse_object(result.text)
    if payload is None:
        raise StandInError(
            f"The model configured for audit reasoning did not return a JSON object at the "
            f"{agent} stage of the regulatory sweep. Nothing was recorded as screened."
        )
    if payload.get("stand_in"):
        raise StandInError(
            "No model was called - the offline stand-in adapter answered. The regulatory "
            "sweep needs a configured audit-reasoning model; no article was screened."
        )
    return payload


def _article_text(chunk: RegulatoryChunk) -> tuple[str, bool]:
    """One article as the screener sees it, and whether it was cut."""
    heading = f"{chunk.article_label or chunk.article_number}"
    title = f" - {chunk.article_title}" if chunk.article_title else ""
    body = chunk.text or ""
    truncated = len(body) > SCREEN_CHARS
    if truncated:
        body = body[:SCREEN_CHARS]
    return (
        f"[{chunk.citation_id}] {chunk.document_code} Article {heading}{title}\n{body}",
        truncated,
    )


async def screen(
    llm: LLMService,
    case_ref: str,
    articles: Sequence[RegulatoryChunk],
    held: Holdings,
) -> dict[str, Coverage]:
    """Every article, judged against what the file contains.

    Batched, and each batch's verdicts are matched back by citation identifier
    rather than by position: a model that returns nine verdicts for eight
    articles must not shift the tenth article's answer onto the ninth.
    """
    period = _period(held)
    out: dict[str, Coverage] = {}
    for chunk in articles:
        out[chunk.citation_id] = Coverage(
            citation_id=chunk.citation_id,
            article_number=chunk.article_number,
            article_title=chunk.article_title,
            document_code=chunk.document_code,
        )

    for start in range(0, len(articles), SCREEN_BATCH):
        batch = articles[start : start + SCREEN_BATCH]
        rendered = []
        for chunk in batch:
            text, truncated = _article_text(chunk)
            rendered.append(text)
            out[chunk.citation_id].truncated = truncated
        payload = await _complete(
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


async def _lines(
    session: AsyncSession, case_id: uuid.UUID, dataset_kind: DatasetKind
) -> tuple[list[Line], int]:
    """The register's lines, stripped of everything the classifier must not see.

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

    rows = (
        (
            await session.execute(
                select(RegisterRow)
                .where(RegisterRow.dataset_id == dataset.id)
                .order_by(RegisterRow.row_number)
            )
        )
        .scalars()
        .all()
    )
    population = len(rows)
    lines = [
        Line(
            row_id=row.id,
            ref=row.invoice_number or f"row {row.row_number}",
            counterparty=row.counterparty_name or "",
            description=(row.description or "").strip(),
        )
        for row in rows
        # A line with no description says nothing a classifier could read. It
        # is left out of the pass and counted in the population, so the share
        # that could not be assessed includes it rather than hiding it.
        if (row.description or "").strip()
    ]
    return lines[:MAX_LINES], population


async def classify(
    llm: LLMService,
    case_ref: str,
    chunk: RegulatoryChunk,
    record: Coverage,
    plan: Examination,
    lines: Sequence[Line],
    held: Holdings,
) -> list[LineVerdict]:
    """One article's criteria, applied to the lines, in batches.

    Verdicts are matched back by the reference the line was sent with. A model
    that renames, reorders or invents a reference loses that line rather than
    having its answer applied to a neighbour: an unmatched verdict is dropped
    and the line stays unassessed, which is true.
    """
    verdicts: list[LineVerdict] = []
    by_ref = {line.ref: line for line in lines}
    activities = ", ".join(held.activities) if held.activities else "not recorded on this case"

    for start in range(0, len(lines), LINE_BATCH):
        batch = lines[start : start + LINE_BATCH]
        payload = await _complete(
            llm,
            prompts.LINE_CLASSIFICATION,
            case_ref=case_ref,
            agent="sweep-classification",
            fields={
                "citation": chunk.citation_id,
                "obligation": record.obligation or "(not stated)",
                "criteria": plan.criteria,
                "disqualifying": "\n".join(f"- {f}" for f in plan.disqualifying_facts) or "(none stated)",
                "activities": activities,
                "lines": "\n".join(
                    f"{line.ref} | {line.counterparty} | {line.description}" for line in batch
                ),
            },
        )
        seen: set[str] = set()
        for entry in payload.get("lines", []):
            if not isinstance(entry, dict):
                continue
            ref = str(entry.get("ref", "")).strip()
            line = by_ref.get(ref)
            if line is None or ref in seen:
                continue
            seen.add(ref)
            try:
                label = Label(str(entry.get("label", "")).strip().upper())
            except ValueError:
                continue
            verdicts.append(
                LineVerdict(
                    row_id=line.row_id,
                    ref=ref,
                    label=label,
                    reason=str(entry.get("reason", "")).strip(),
                )
            )
        # Lines the batch did not come back with are unassessed, not clean.
        for line in batch:
            if line.ref not in seen:
                verdicts.append(
                    LineVerdict(
                        row_id=line.row_id,
                        ref=line.ref,
                        label=Label.UNCLEAR,
                        reason="No classification was returned for this line.",
                    )
                )
    return verdicts


async def quantify(session: AsyncSession, candidate: Candidate, verdicts: Sequence[LineVerdict]) -> Candidate:
    """The money, computed here, from the rows the classifier named.

    ``vat_at_risk`` is the VAT *recorded on the engaged lines*, not an
    assessment: one line may aggregate two supplies, and whether the deduction
    actually falls away turns on facts the register does not carry. Naming it
    for what it is keeps the claim no wider than what was tested.
    """
    candidate.engaged = [v for v in verdicts if v.label is Label.ENGAGES]
    candidate.excluded = [v for v in verdicts if v.label is Label.EXCLUDED]
    candidate.unclear = [v for v in verdicts if v.label is Label.UNCLEAR]
    candidate.lines_examined = len(verdicts)

    if not candidate.engaged:
        return candidate

    rows = (
        (
            await session.execute(
                select(RegisterRow).where(RegisterRow.id.in_([v.row_id for v in candidate.engaged]))
            )
        )
        .scalars()
        .all()
    )
    candidate.amount = quantise(sum((row.amount_excl_vat or Decimal(0) for row in rows), start=Decimal(0)))
    candidate.vat_at_risk = quantise(sum((row.vat_charged or Decimal(0) for row in rows), start=Decimal(0)))
    return candidate


# ------------------------------------------------------------------- sweep


_DATASETS = {
    "SALES_REGISTER": DatasetKind.SALES_REGISTER,
    "PURCHASE_REGISTER": DatasetKind.PURCHASE_REGISTER,
}


async def run(
    session: AsyncSession,
    llm: LLMService,
    *,
    case_id: uuid.UUID,
    case_ref: str,
    document_codes: tuple[str, ...] = (),
    only_articles: tuple[int, ...] = (),
) -> SweepResult:
    """Work the corpus against one case's file, article by article.

    ``only_articles`` narrows the sweep for a targeted re-run - an auditor
    asking "look at 50 again with the new register" - and never widens it. It
    does not change what any article means; it changes how many are read.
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

    records = await screen(llm, case_ref, articles, held)
    result.coverage = [records[a.citation_id] for a in articles]

    by_citation = {a.citation_id: a for a in articles}
    for record in result.coverage:
        if record.verdict is not Verdict.TESTABLE:
            continue
        chunk = by_citation[record.citation_id]
        plans = await examine(llm, case_ref, chunk, record, held)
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

            # MEASURE rules are handed to the deterministic layer rather than
            # answered here. A quantity, a date or a threshold is Python's, and
            # a model asked for one produces a figure nobody can check.
            if plan.method is not Method.READ_LINES:
                continue

            kind = _DATASETS.get(plan.dataset)
            if kind is None:
                record.reason = f"{record.reason} {named}: no readable register was named.".strip()
                continue

            lines, population = await _lines(session, case_id, kind)
            if not lines:
                record.reason = (
                    f"{record.reason} {named}: {plan.dataset} holds no line descriptions, "
                    "so the criteria could not be applied."
                ).strip()
                continue

            verdicts = await classify(llm, case_ref, chunk, record, plan, lines, held)
            candidate = Candidate(
                citation_id=chunk.citation_id,
                article_number=chunk.article_number,
                article_title=chunk.article_title,
                document_code=chunk.document_code,
                obligation=record.obligation,
                rule=plan.rule,
                criteria=plan.criteria,
                dataset=plan.dataset,
                population=population,
                what_would_settle_it=plan.what_would_settle_it,
                disqualifying_facts=plan.disqualifying_facts,
            )
            candidate = await quantify(session, candidate, verdicts)
            # Summed across the article's rules rather than overwritten: two
            # rules read the register twice, and reporting one pass would say
            # less was looked at than was.
            record.lines_examined += candidate.lines_examined
            record.lines_unclear += len(candidate.unclear)

            if population > len(lines):
                result.notes.append(
                    f"{named}: {len(lines)} of {population} lines were read "
                    f"(ceiling {MAX_LINES}). The remainder is unassessed, not clean."
                )
            if candidate.engaged:
                record.candidate = True
            result.candidates.append(candidate)

    result.candidates.sort(key=lambda c: c.vat_at_risk, reverse=True)
    return result
