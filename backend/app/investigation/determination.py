"""The decision at the end of the standard, and the record it leaves.

What this module builds is a prompt, not a conclusion. It assembles everything
an auditor needs to decide what to do about a request nobody answered - what
was asked, what was chased, what is still missing, what the absence cost the
audit, and what the Regulations provide - and then decides none of it.

Three rules hold throughout, and every one of them is a rule about what is
*not* here:

* **Nothing is pre-selected.** There is no default treatment and no default
  penalty position. A default is the system making the auditor's decision
  quietly, and this is the one decision on a case that has to be a person's.
* **No amount is calculated anywhere.** Whether a penalty arises is a
  characterisation; what it comes to follows a published classification and a
  decision this platform is no part of. A number in a draft is a number that
  gets quoted.
* **No provision is named that was not retrieved.** The queries below ask about
  obligations and consequences, never about article numbers. Where the corpus
  answers nothing, the screen shows no provisions and says so - an issue is
  allowed to have no regulatory basis, and is not allowed to have one we made
  up.

The cost to the audit is the block that makes a decision possible. "They did
not answer" is not something an auditor can weigh; "nine checks could not run,
and all nine needed only the purchase register" is. It is assembled from what
the rules themselves declared they needed, and it is stated as a limitation of
the audit rather than as a failing of the taxpayer - the same distinction the
engine already enforces when a property of an export would otherwise produce a
screen of Criticals.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.regulation import RegulationSource, is_configured, null_source
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from .enums import NonResponseTreatment, PenaltyPosition, RuleStatus
from .models import NonResponseDetermination, RuleResult, TaxpayerRequest

#: What the decision screen asks the corpus about, and in which order it shows
#: what comes back.
#:
#: Questions about obligations and consequences. Not one of them names an
#: article, because the provision that answers a question is whatever the
#: corpus holds for the period under audit - and a number written into this
#: file would be a citation nobody looked up.
QUERIES: tuple[tuple[str, str], ...] = (
    (
        "cooperation",
        "the taxable person's obligation to cooperate with an examination conducted by the "
        "Authority, and to provide the information, records and accounting documents "
        "requested during that examination",
    ),
    (
        "non_cooperation",
        "what the Authority's officials may do where a taxable person does not cooperate by "
        "providing the information requested during an examination",
    ),
    (
        "assessment",
        "the Authority issuing an assessment of a taxable person's obligations for a tax "
        "period, and what that assessment must state",
    ),
    (
        "penalty",
        "the fine for failing to keep invoices, books and accounting records, for obstructing "
        "the Authority's employees in their duties, and for breaching any other provision of "
        "the Law or the Regulations",
    ),
)

#: Provisions shown per question. Two, because a screen that recites whole
#: articles is one nobody reads.
_PER_QUERY = 2


@dataclass(frozen=True, slots=True)
class Provision:
    """One retrieved provision, as the corpus returned it."""

    topic: str
    reference: str
    title: str
    text: str
    citation_id: str


@dataclass(frozen=True, slots=True)
class Cost:
    """What the absence cost the audit, in checks rather than in adjectives."""

    checks_total: int
    checks_not_run: int
    #: Document kind to the number of checks that could not run for want of it.
    #: A check waiting on two documents is counted under both, because
    #: attaching either one alone does not run it.
    waiting_on: tuple[tuple[DocumentKind, str, int], ...]
    #: True where no round has been run, so nothing has been measured at all.
    #: Distinct from a round that ran and found nothing blocked, which is what
    #: a zero here would otherwise look like.
    unmeasured: bool

    def statement(self) -> str:
        """The effect in one paragraph, as a limitation of the audit.

        Seeded for the auditor to edit. Deliberately about what could not be
        performed, never about what the taxpayer failed - the figures are facts
        about the file, and a sentence that turns them into a failing of the
        taxpayer would be a finding nobody tested.
        """
        if self.unmeasured:
            return (
                "No analysis has been run on this case, so the effect of the missing information "
                "has not been measured."
            )
        if not self.checks_not_run:
            return (
                "Every check the rulebook could bring to bear on this case ran. The information "
                "not provided did not prevent any of them."
            )
        parts = [
            f"{self.checks_not_run} of {self.checks_total} checks could not be performed on the "
            "information provided."
        ]
        for _, label, count in self.waiting_on:
            parts.append(f"{count} of them required the {label.lower()}, which was not provided.")
        return " ".join(parts)


@dataclass(frozen=True, slots=True)
class Prospect:
    """Everything the decision screen shows, and nothing it decides."""

    request_id: uuid.UUID
    request_number: str
    days_elapsed: int
    items_asked: int
    items_received: int
    outstanding: tuple[str, ...]
    reminders: tuple[tuple[int, str], ...]
    cost: Cost
    provisions: tuple[Provision, ...]
    #: Why no provision is shown, where none is. Empty when some are.
    provisions_note: str
    already_decided: bool


async def provisions_for(regulation: RegulationSource | None) -> list[Provision]:
    """The provisions behind the decision, retrieved rather than recited.

    Returns nothing where no corpus is configured or the retrieval finds
    nothing. Both are the same answer to the screen: no provisions, and a note
    saying why. Nothing is composed from parts to fill the space.
    """
    source = regulation or null_source()
    if not is_configured(source):
        return []
    found: list[Provision] = []
    seen: set[str] = set()
    for topic, query in QUERIES:
        for hit in await source.search(query, top_k=_PER_QUERY):
            key = hit.citation_id or hit.reference
            if not hit.reference or not hit.excerpt.strip() or key in seen:
                continue
            seen.add(key)
            found.append(
                Provision(
                    topic=topic,
                    reference=hit.reference,
                    title=hit.title,
                    text=hit.excerpt.strip(),
                    citation_id=hit.citation_id,
                )
            )
    return found


async def cost_of_the_absence(session: AsyncSession, case_id: uuid.UUID) -> Cost:
    """Which checks could not run, and what each of them was waiting on.

    Read off the latest round's results and each rule's own declaration of what
    it needs, rather than parsed back out of the messages it wrote. A sentence
    is a rendering of a fact; the fact is in the registry.
    """
    from ..rules.registry import get_rule
    from .models import InvestigationRound

    latest = await session.scalar(
        select(InvestigationRound)
        .where(InvestigationRound.case_id == case_id)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    if latest is None:
        return Cost(checks_total=0, checks_not_run=0, waiting_on=(), unmeasured=True)

    results = (
        (await session.execute(select(RuleResult).where(RuleResult.round_id == latest.id))).scalars().all()
    )
    if not results:
        return Cost(checks_total=0, checks_not_run=0, waiting_on=(), unmeasured=True)

    from .service import _DATASET_DOCUMENTS

    held = {
        _DATASET_DOCUMENTS.get(dataset)
        for dataset in await _datasets_on(session, case_id)
        if _DATASET_DOCUMENTS.get(dataset) is not None
    }
    counts: Counter[DocumentKind] = Counter()
    not_run = 0
    for result in results:
        if result.status is not RuleStatus.NOT_RUN:
            continue
        not_run += 1
        rule = get_rule(result.rule_code)
        if rule is None:
            continue
        for dataset_kind in rule.spec.requires:
            kind = _DATASET_DOCUMENTS.get(dataset_kind)
            if kind is not None and kind not in held:
                counts[kind] += 1

    waiting = tuple(
        (kind, DOCUMENT_KIND_LABELS.get(kind, kind.value), count)
        for kind, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0].value))
    )
    return Cost(
        checks_total=len(results),
        checks_not_run=not_run,
        waiting_on=waiting,
        unmeasured=False,
    )


async def _datasets_on(session: AsyncSession, case_id: uuid.UUID) -> set:
    from .models import Dataset

    rows = await session.execute(
        select(Dataset.kind).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
    )
    return set(rows.scalars().all())


async def prospect(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    regulation: RegulationSource | None = None,
) -> tuple[Prospect | None, str]:
    """What the decision screen shows for one request.

    Refuses with a reason rather than opening an empty screen where the request
    is not on this case, or where its clock never ran - a decision taken
    against a period nobody can measure is one the taxpayer can dispute on its
    face.
    """
    from . import clocks

    request = await session.get(TaxpayerRequest, request_id)
    if request is None or request.case_id != case_id:
        return None, "That request is not on this case."

    standing = next((c for c in await clocks.for_case(session, case_id) if c.request_id == request_id), None)
    if standing is None:
        return None, "That request has no response clock."
    if standing.days is None:
        return None, standing.reason

    outstanding: list[str] = []
    received = 0
    for item in await _items(session, request_id):
        if item.status.value in ("OUTSTANDING", "INSUFFICIENT"):
            outstanding.append(item.description)
        elif item.status.value == "RECEIVED":
            received += 1

    found = await provisions_for(regulation)
    note = ""
    if not found:
        source = regulation or null_source()
        note = (
            f"{source.describe()} returned nothing for the questions this screen asks, so no "
            "provision is shown. None is composed here."
        )

    existing = await session.scalar(
        select(NonResponseDetermination).where(NonResponseDetermination.request_id == request_id)
    )

    return (
        Prospect(
            request_id=request_id,
            request_number=request.request_number,
            days_elapsed=standing.days,
            items_asked=standing.total,
            items_received=received,
            outstanding=tuple(outstanding),
            reminders=tuple((n, d.isoformat()) for n, d in standing.reminders_on),
            cost=await cost_of_the_absence(session, case_id),
            provisions=tuple(found),
            provisions_note=note,
            already_decided=existing is not None,
        ),
        "",
    )


async def _items(session: AsyncSession, request_id: uuid.UUID):
    from .models import RequestItem

    rows = await session.execute(select(RequestItem).where(RequestItem.request_id == request_id))
    return rows.scalars().all()


async def record(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    basis: str,
    effect: str,
    treatment: NonResponseTreatment,
    treatment_note: str,
    penalty_position: PenaltyPosition,
    penalty_limb,
    penalty_note: str,
    citation_ids: list[str],
    actor: str,
    regulation: RegulationSource | None = None,
) -> tuple[NonResponseDetermination | None, str]:
    """Writes the position the auditor took, and moves nothing.

    Recording a determination does not close the case, does not advance its
    status, signs nothing off and creates no finding. It stops that request
    escalating and gives the report something true to say about a hole in the
    evidence. The auditor moves the case on themselves, which is the whole
    point of a screen that asks them to decide.

    What was outstanding and what it cost are frozen here rather than looked up
    later, because the question the report answers is what was missing *when
    somebody concluded*. Read against today's completeness, a determination
    would show items that arrived afterwards as though they had been missing
    all along, and would silently rewrite the basis on which an audit ended.

    Only citations that were actually retrieved are stored. An id the caller
    made up is dropped rather than kept, because a reference in a report is a
    thing somebody will look up.
    """
    standing, reason = await prospect(session, case_id, request_id, regulation=regulation)
    if standing is None:
        return None, reason
    if not basis.strip():
        return None, (
            "A determination needs the basis on which the audit is being concluded. An "
            "assessment has to state how it was arrived at, and that basis is yours to write."
        )
    if penalty_position is PenaltyPosition.REFERRED and penalty_limb is None:
        return None, (
            "Referring a penalty needs the provision it is referred under. Which one applies, "
            "if any, is your characterisation and the system proposes none."
        )

    retrieved = {p.citation_id: p for p in standing.provisions if p.citation_id}
    citations = [
        {"citation_id": p.citation_id, "reference": p.reference, "title": p.title}
        for key in citation_ids
        if (p := retrieved.get(key)) is not None
    ]

    existing = await session.scalar(
        select(NonResponseDetermination).where(NonResponseDetermination.request_id == request_id)
    )
    row = existing or NonResponseDetermination(case_id=case_id, request_id=request_id)
    row.days_elapsed = standing.days_elapsed
    row.outstanding = list(standing.outstanding)
    row.reminders = [{"number": n, "sent_on": d} for n, d in standing.reminders]
    row.coverage = {
        "checks_total": standing.cost.checks_total,
        "checks_not_run": standing.cost.checks_not_run,
        "unmeasured": standing.cost.unmeasured,
        "waiting_on": [
            {"document": kind.value, "label": label, "checks": count}
            for kind, label, count in standing.cost.waiting_on
        ],
    }
    row.effect = effect.strip() or standing.cost.statement()
    row.basis = basis.strip()
    row.treatment = treatment
    row.treatment_note = treatment_note.strip()
    row.penalty_position = penalty_position
    row.penalty_limb = penalty_limb
    row.penalty_note = penalty_note.strip()
    row.citations = citations
    row.decided_by = actor
    row.decided_at = datetime.now(UTC)
    row.updated_at = datetime.now(UTC)
    if existing is None:
        session.add(row)
    await session.flush()
    return row, ""


async def for_case(session: AsyncSession, case_id: uuid.UUID) -> list[NonResponseDetermination]:
    """Every determination on the case, oldest first."""
    rows = await session.execute(
        select(NonResponseDetermination)
        .where(NonResponseDetermination.case_id == case_id)
        .order_by(NonResponseDetermination.decided_at)
    )
    return list(rows.scalars().all())


__all__ = [
    "QUERIES",
    "Cost",
    "Prospect",
    "Provision",
    "cost_of_the_absence",
    "for_case",
    "prospect",
    "provisions_for",
    "record",
]
