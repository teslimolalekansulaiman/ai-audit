"""Turning candidate evidence requests into the smallest plan that would settle them.

The rules produce one candidate per open issue per strategy, each with a real
population and a real sample. That is the right raw material and the wrong thing
to send: two issues that both want the same supplier's invoices become two
requests, a document the case already holds gets asked for again, and the letter
arrives as a list of everything that could conceivably help.

So a planning pass sits between the candidates and the auditor, and it does
three things, all of them deterministic:

**Ask what is already held.** A request for a document type the case already has
is either unnecessary or needs a stated reason - the copy supplied was
unreadable, or covered the wrong period. Silently asking again is how a taxpayer
learns the requests are not being read.

**Consolidate what overlaps.** Two candidates for the same document type whose
populations intersect are one request. The merged request keeps the trace back
to every issue it serves, because the auditor needs to know what answering it
would settle - and that is precisely what a naive merge loses.

**Say what it would settle.** Each request states what decision becomes possible
if the evidence is sufficient, which is a different question from what the
document proves, and the one an auditor uses to decide whether the request is
worth making.

What this module does not do is rank by a model's confidence. A request carries
a priority and a stated reason; a model's "HIGH" is a number nobody can argue
with, and the two things an auditor can argue with are how urgent it is and why
it is needed.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from .enums import DatasetKind, ParseStatus, Priority
from .ingestion import DOCUMENT_TO_DATASET
from .models import Dataset

#: Priorities in the order an auditor works them.
_ORDER: dict[Priority, int] = {
    Priority.CRITICAL: 0,
    Priority.HIGH: 1,
    Priority.MEDIUM: 2,
    Priority.LOW: 3,
}


@dataclass(slots=True)
class Candidate:
    """One request a rule strategy would make, before the plan is settled."""

    flag_state_id: uuid.UUID
    issue_title: str
    document_kind: DocumentKind
    proves: str
    expected_resolution: str
    priority: Priority
    population_count: int
    population_value: Decimal | None
    #: The transaction references this request is scoped to.
    references: tuple[str, ...] = ()
    counterparties: tuple[str, ...] = ()
    sampling_method: str = ""
    sampling_criteria: tuple[str, ...] = ()


@dataclass(slots=True)
class PlannedRequest:
    """One request as it will be put to the auditor."""

    document_kind: DocumentKind
    proves: str
    expected_resolution: str
    priority: Priority
    #: Every issue this request would help resolve, and how much of each it
    #: covers. Survives consolidation, which is the point of carrying it.
    issues: dict[uuid.UUID, int] = field(default_factory=dict)
    issue_titles: tuple[str, ...] = ()
    population_count: int = 0
    population_value: Decimal | None = None
    references: tuple[str, ...] = ()
    counterparties: tuple[str, ...] = ()
    sampling_method: str = ""
    sampling_criteria: tuple[str, ...] = ()
    #: What the case already holds that bears on this. Empty when nothing does.
    evidence_held: str = ""
    #: Set when the request was dropped rather than made, and why.
    withheld: str = ""

    @property
    def scope(self) -> dict:
        """What is being asked for, narrowly enough to be actionable."""
        return {
            "transaction_refs": list(self.references),
            "counterparties": list(self.counterparties),
            "population_count": self.population_count,
            "sampling_method": self.sampling_method,
            "sampling_criteria": list(self.sampling_criteria),
        }

    def label(self) -> str:
        return DOCUMENT_KIND_LABELS.get(self.document_kind, self.document_kind.value)


@dataclass(slots=True)
class Plan:
    """The requests to put to the auditor, and what was left out of them."""

    requests: list[PlannedRequest] = field(default_factory=list)
    #: Candidates that were merged, and candidates that were not made at all.
    notes: list[str] = field(default_factory=list)

    @property
    def withheld(self) -> list[PlannedRequest]:
        return [request for request in self.requests if request.withheld]

    @property
    def proposed(self) -> list[PlannedRequest]:
        return [request for request in self.requests if not request.withheld]


async def plan(session: AsyncSession, case_id: uuid.UUID, candidates: Sequence[Candidate]) -> Plan:
    """The smallest set of requests that would settle what the candidates raise.

    An empty plan is a valid answer: where every open issue can be resolved from
    what is already held, the right request list is no requests at all.
    """
    held = await _already_held(session, case_id)
    merged = _consolidate(candidates)
    built = Plan()

    for request in merged:
        note = held.get(request.document_kind)
        if note:
            request.evidence_held = note
            request.withheld = (
                f"Not requested: the case already holds {request.label().lower()} and it parsed. "
                f"Ask again only if that copy is unreadable, covers the wrong period, or does not "
                f"reach these transactions - and say which."
            )
        built.requests.append(request)

    built.notes = _notes(candidates, built)
    built.requests.sort(key=lambda r: (bool(r.withheld), _ORDER.get(r.priority, 9)))
    return built


async def _already_held(session: AsyncSession, case_id: uuid.UUID) -> dict[DocumentKind, str]:
    """What the case already has, by the document kind a request would name.

    Only datasets that actually parsed count. A file attached and unreadable is
    not evidence held; treating it as such is how an auditor stops asking for
    the one document that would have settled the case.
    """
    rows = (
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.parse_status == ParseStatus.PARSED)
            )
        )
        .scalars()
        .all()
    )
    by_dataset: dict[DatasetKind, Dataset] = {row.kind: row for row in rows}

    held: dict[DocumentKind, str] = {}
    for document, dataset_kind in DOCUMENT_TO_DATASET.items():
        found = by_dataset.get(dataset_kind)
        if found is None:
            continue
        rows_seen = found.row_count or 0
        held[document] = (
            f"{DOCUMENT_KIND_LABELS.get(document, document.value)} is attached and parsed"
            + (f", {rows_seen} row(s)" if rows_seen else "")
            + "."
        )
    return held


def _consolidate(candidates: Sequence[Candidate]) -> list[PlannedRequest]:
    """One request per document kind, carrying every issue it would serve.

    Keyed on the document type alone rather than on the population, because two
    requests for the same kind of document are one thing to ask a taxpayer for
    however little their transactions overlap - and the references from both go
    into the scope, so nothing is dropped by merging.
    """
    merged: dict[DocumentKind, PlannedRequest] = {}
    for candidate in candidates:
        request = merged.get(candidate.document_kind)
        if request is None:
            request = PlannedRequest(
                document_kind=candidate.document_kind,
                proves=candidate.proves,
                expected_resolution=candidate.expected_resolution,
                priority=candidate.priority,
                sampling_method=candidate.sampling_method,
                sampling_criteria=candidate.sampling_criteria,
            )
            merged[candidate.document_kind] = request

        request.issues[candidate.flag_state_id] = candidate.population_count
        request.issue_titles = tuple(dict.fromkeys((*request.issue_titles, candidate.issue_title)))
        request.population_count += candidate.population_count
        request.population_value = _add(request.population_value, candidate.population_value)
        request.references = tuple(dict.fromkeys((*request.references, *candidate.references)))
        request.counterparties = tuple(dict.fromkeys((*request.counterparties, *candidate.counterparties)))
        # The most urgent issue this request serves sets its priority: an item
        # that would settle a Critical is not Medium because it also happens to
        # settle something smaller.
        if _ORDER.get(candidate.priority, 9) < _ORDER.get(request.priority, 9):
            request.priority = candidate.priority
        if len(request.issue_titles) > 1:
            request.expected_resolution = (
                f"Settles {len(request.issue_titles)} open issue(s): {'; '.join(request.issue_titles)}."
            )
    return list(merged.values())


def _notes(candidates: Sequence[Candidate], built: Plan) -> list[str]:
    """What the plan did to the candidates, so the auditor can see the reasoning."""
    notes: list[str] = []
    if not candidates:
        return ["No open issue needs evidence the case does not already hold."]

    merged = len(candidates) - len(built.requests)
    if merged > 0:
        notes.append(
            f"{merged} overlapping request(s) were consolidated: two issues wanting the same "
            f"document are one thing to ask the taxpayer for."
        )
    withheld = built.withheld
    if withheld:
        names = ", ".join(request.label().lower() for request in withheld)
        notes.append(
            f"{len(withheld)} request(s) were not made because the case already holds what they "
            f"ask for: {names}."
        )
    if not built.proposed:
        notes.append(
            "Nothing is being asked for. Every open issue can be worked from evidence already "
            "held, which is a valid plan rather than an empty one."
        )
    return notes


def _add(left: Decimal | None, right: Decimal | None) -> Decimal | None:
    if left is None:
        return right
    if right is None:
        return left
    return left + right
