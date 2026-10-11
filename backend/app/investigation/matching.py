"""What came back against what was asked for, decided by reading the files.

The platform could already record that a document arrived and that a person
judged it sufficient. Between those two facts sits a third nobody was asking:
*is this the thing that was requested at all*. Without it, `_item_status`
returned RECEIVED the moment anything was attached - a bank statement sent
against a request for purchase invoices closed the item, and the screen showed
a request answered.

So a match carries three states rather than one, and they are three because
they are settled by three different things:

    response      did it arrive, and does it reach everything the request
                  named - counted, not judged
    validation    is it the kind of document that was asked for, and could it
                  be read - taken from the file's own content
    sufficiency   does it answer the question - a person's, always, and never
                  inferred from either of the others

The middle one is the new one, and the whole of §6 turns on it: *"do not mark a
request satisfied merely because a document filename resembles the requested
kind"*. A filename is a claim, and so is the kind chosen in the upload form.
What the sheets were actually read as is neither, and that is what this
compares.

Two things this deliberately does not do. It never advances sufficiency: a
valid document that covers every reference asked for is still PENDING_REVIEW,
because whether the invoices explain the treatment is not a thing counting can
settle. And it never discards an arrival it cannot place - a document sent
against nothing, or carrying nothing matchable, is reported as such and kept,
because a taxpayer who sends the right thing under the wrong cover has still
sent the right thing.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import (
    DOCUMENT_KIND_LABELS,
    DocumentKind,
    DocumentPack,
    EvidenceSufficiency,
)
from ..models import CaseDocument
from .enums import (
    REGISTER_DATASETS,
    AskKind,
    ParseStatus,
    RequestItemStatus,
    ResponseState,
    ValidationState,
)
from .models import (
    Dataset,
    EvidenceRow,
    EvidenceSubmission,
    PackSheet,
    RegisterRow,
    RequestItem,
    TaxpayerRequest,
)

#: Keys an evidence row may carry its transaction reference under. Read in
#: order; the first present one wins. Not a vocabulary of meaning - these are
#: the canonical field names the ingestion layer already maps headers onto, so
#: this list grows only when that mapping does.
_REFERENCE_KEYS: tuple[str, ...] = ("invoice_number", "evidence_reference", "reference")


@dataclass(frozen=True, slots=True)
class Arrival:
    """One document that turned up, described by what is in it.

    `stated_kind` is what the upload said it was and `read_kinds` is what the
    sheets were actually settled as. Keeping both is the point: a mismatch is
    the finding, and reporting only one of them hides it.
    """

    document_id: uuid.UUID
    filename: str
    stated_kind: DocumentKind
    read_kinds: frozenset[DocumentKind]
    parsed: bool
    pack: DocumentPack = DocumentPack.INITIAL
    #: Empty when the file carries nothing that could be matched to a request.
    references: frozenset[str] = frozenset()

    @property
    def from_taxpayer(self) -> bool:
        """Whether this came back in answer to something, rather than with the pack.

        The initial pack is not unsolicited - it is the evidence the case
        started from. Only what arrived after a request went out can be an
        answer to nothing.
        """
        return self.pack in (DocumentPack.ADDITIONAL, DocumentPack.UNSOLICITED)

    def is_kind(self, wanted: DocumentKind) -> bool:
        """Whether what was read matches what was asked for.

        Falls back to the stated kind only where nothing was read at all, so an
        unclassified attachment is not called wrong on no evidence.
        """
        if self.read_kinds:
            return wanted in self.read_kinds
        return self.stated_kind is wanted


@dataclass(slots=True)
class Match:
    """One request item against everything that came back for it."""

    request_item_id: uuid.UUID
    document_ids: tuple[uuid.UUID, ...] = ()
    response_state: ResponseState = ResponseState.NOT_RECEIVED
    validation_state: ValidationState = ValidationState.PENDING
    #: The references the request named that nothing received reaches.
    missing_components: tuple[str, ...] = ()
    #: How the states above were arrived at, in the auditor's terms.
    reasoning: str = ""
    requires_auditor_review: bool = False

    @property
    def settled(self) -> bool:
        """Whether anything further can be decided without a person."""
        return self.response_state is ResponseState.NOT_RECEIVED


@dataclass(slots=True)
class Matching:
    """Every request item on a case, and what nobody asked for."""

    matches: list[Match] = field(default_factory=list)
    #: Documents that answer no request item. Kept, never discarded.
    unsolicited: list[Arrival] = field(default_factory=list)

    @property
    def outstanding(self) -> list[Match]:
        return [m for m in self.matches if m.response_state is not ResponseState.RECEIVED]


async def match(session: AsyncSession, case_id: uuid.UUID) -> Matching:
    """Places every document that came back against what was asked for.

    Runs before the round that reassesses the issues, because an issue reopened
    on evidence that turned out to be the wrong document is worse than one left
    open: it has been worked, and the work was against nothing.
    """
    items = await _items_for(session, case_id)
    arrivals = await _arrivals(session, case_id)
    submissions = await _submissions_by_item(session, [item.id for item in items])

    built = Matching()
    answered: set[uuid.UUID] = set()

    for item in items:
        received = [
            arrivals[s.document_id] for s in submissions.get(item.id, []) if s.document_id in arrivals
        ]
        answered.update(arrival.document_id for arrival in received)
        built.matches.append(match_item(item, received))

    built.unsolicited = [
        arrival
        for document_id, arrival in arrivals.items()
        if document_id not in answered and arrival.from_taxpayer
    ]
    return built


def match_item(item: RequestItem, arrivals: Sequence[Arrival]) -> Match:
    """The three states for one request item, from the files that came back.

    Deterministic throughout. Every branch either counts something or compares
    two document kinds, and none of them decides whether the evidence answers
    the question - that is the auditor's, and it stays PENDING_REVIEW here
    however clean the arithmetic comes out.
    """
    built = Match(request_item_id=item.id)

    if item.status is RequestItemStatus.WITHDRAWN:
        built.reasoning = "The auditor withdrew this item, so nothing is expected against it."
        return built

    if item.ask_kind is AskKind.INFORMATION or item.document_kind is None:
        # A question is answered in the taxpayer's own words, and those arrive
        # as prose rather than as a file. Matched here as though a document
        # should have come against it, an information ask would sit outstanding
        # for as long as the case ran while its answer sat in the
        # correspondence tab - so it is handed to the auditor instead, which is
        # who decides whether an explanation explains anything.
        built.requires_auditor_review = True
        built.reasoning = (
            "This item asks for an explanation rather than a document. Whether the taxpayer's "
            "reply answers it is not something a file arriving can settle."
        )
        return built

    wanted = DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)

    if not arrivals:
        built.reasoning = f"Nothing has been received against this request for {wanted.lower()}."
        return built

    built.document_ids = tuple(arrival.document_id for arrival in arrivals)
    built.requires_auditor_review = True

    unreadable = [a for a in arrivals if not a.parsed]
    wrong = [a for a in arrivals if a.parsed and not a.is_kind(item.document_kind)]
    usable = [a for a in arrivals if a.parsed and a.is_kind(item.document_kind)]

    if not usable:
        built.validation_state = ValidationState.INVALID
        built.response_state = ResponseState.UNCLEAR
        built.missing_components = tuple(item.transaction_refs or ())
        built.reasoning = _why_invalid(unreadable, wrong, wanted)
        return built

    built.validation_state = ValidationState.VALID
    asked = tuple(dict.fromkeys(item.transaction_refs or ()))
    reached: set[str] = set()
    for arrival in usable:
        reached |= arrival.references

    if not asked:
        # Nothing to count against. The request named a document type and not a
        # set of transactions, so arrival is the whole of what can be checked.
        built.response_state = ResponseState.RECEIVED
        built.reasoning = (
            f"{_count(usable)} received and read as {wanted.lower()}. The request named no "
            f"individual transactions, so there is nothing further to check by counting - "
            f"whether it answers the question is yours."
        )
        return built

    if not reached:
        # The documents carry no transaction reference at all, which is a
        # property of the document type rather than a shortfall: a trial
        # balance holds account codes, a contract holds neither. Scoring one
        # against a list of invoice numbers would report a failure that was
        # never testable - and the references a request carries are whatever
        # the issue behind it recorded, which for a reconciliation difference
        # is a line label rather than a transaction at all.
        built.response_state = ResponseState.RECEIVED
        built.reasoning = (
            f"{_count(usable)} received and read as {wanted.lower()}. It carries no transaction "
            f"references to match against the {len(asked)} the request named, so arrival is the "
            f"whole of what could be checked here - whether it answers the question is yours."
        )
        return built

    covered = [ref for ref in asked if ref in reached]
    missing = tuple(ref for ref in asked if ref not in reached)
    built.missing_components = missing

    if not covered:
        # It carries references and none of them are the ones asked for, which
        # is a different and more interesting state than carrying none at all.
        built.response_state = ResponseState.UNCLEAR
        built.reasoning = (
            f"{_count(usable)} received and read as {wanted.lower()}, but nothing in it carries a "
            f"reference matching the {len(asked)} transaction(s) the request named. It may still "
            f"answer them; nothing here can show that it does."
        )
        return built

    if missing:
        built.response_state = ResponseState.PARTIAL
        built.reasoning = (
            f"{_count(usable)} received and read as {wanted.lower()}, reaching {len(covered)} of "
            f"the {len(asked)} transaction(s) the request named. {len(missing)} are not covered by "
            f"anything received."
        )
        return built

    built.response_state = ResponseState.RECEIVED
    built.reasoning = (
        f"{_count(usable)} received and read as {wanted.lower()}, reaching all {len(asked)} "
        f"transaction(s) the request named. Whether they answer the question is yours."
    )
    return built


def item_status(
    current: RequestItemStatus,
    submissions: Sequence[object],
    response: ResponseState = ResponseState.NOT_RECEIVED,
) -> RequestItemStatus:
    """What an item is, once arrival, validity and judgement are separate.

    Lives here rather than beside the other service derivations because it is
    the other half of the match: what the states above add up to. Two copies of
    this rule is how the two would drift, and the drift would be invisible -
    both would keep returning a plausible status.

    A reviewer's judgement outranks everything, in either direction: they have
    read the document, and nothing counted here has. Below that sits the change
    this function exists for. It used to end by returning RECEIVED for anything
    that had arrived at all, so a bank statement sent against a request for
    purchase invoices closed the item and the screen showed it answered.
    """
    if current is RequestItemStatus.WITHDRAWN:
        return current
    judgements = {getattr(s, "sufficiency", "") for s in submissions}
    if EvidenceSufficiency.INSUFFICIENT.value in judgements:
        return RequestItemStatus.INSUFFICIENT
    if EvidenceSufficiency.SUFFICIENT.value in judgements:
        return RequestItemStatus.RECEIVED
    if not submissions:
        return RequestItemStatus.OUTSTANDING
    if response is ResponseState.RECEIVED:
        return RequestItemStatus.RECEIVED
    # Something came and does not settle the item: the wrong document, an
    # unreadable one, or one reaching only part of what was asked for. The
    # request stays open, and the item now carries why.
    return RequestItemStatus.OUTSTANDING


# --------------------------------------------------------------------- reading
async def _items_for(session: AsyncSession, case_id: uuid.UUID) -> list[RequestItem]:
    rows = await session.execute(
        select(RequestItem)
        .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
        .where(TaxpayerRequest.case_id == case_id)
        .order_by(RequestItem.id)
    )
    return list(rows.scalars())


async def _submissions_by_item(
    session: AsyncSession, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[EvidenceSubmission]]:
    if not item_ids:
        return {}
    rows = await session.execute(
        select(EvidenceSubmission).where(EvidenceSubmission.request_item_id.in_(item_ids))
    )
    by_item: dict[uuid.UUID, list[EvidenceSubmission]] = {}
    for row in rows.scalars():
        by_item.setdefault(row.request_item_id, []).append(row)
    return by_item


async def arrivals_for(
    session: AsyncSession, case_id: uuid.UUID, document_ids: Sequence[uuid.UUID] | None = None
) -> list[Arrival]:
    """The named documents, described by what was read out of them.

    Ordered as the ids were given, so a match reports what came back in the
    order it was attached rather than in whatever order the rows come out.
    """
    if document_ids is not None and not document_ids:
        return []
    found = await _arrivals(session, case_id, document_ids)
    if document_ids is None:
        return list(found.values())
    return [found[document_id] for document_id in document_ids if document_id in found]


async def _arrivals(
    session: AsyncSession, case_id: uuid.UUID, document_ids: Sequence[uuid.UUID] | None = None
) -> dict[uuid.UUID, Arrival]:
    """Every current document on the case, described by what was read out of it.

    Current only. A file replaced or withdrawn after a round is kept for that
    round, and answers nothing now: a request it alone answered is outstanding
    again, exactly as it was when such a file was deleted, and a replacement
    answers in its place.
    """
    query = select(CaseDocument).where(CaseDocument.case_id == case_id, CaseDocument.superseded_by.is_(None))
    if document_ids is not None:
        query = query.where(CaseDocument.id.in_(document_ids))
    documents = list((await session.execute(query)).scalars())
    if not documents:
        return {}

    wanted = [document.id for document in documents]
    sheets = list(
        (
            await session.execute(
                select(PackSheet).where(PackSheet.case_id == case_id, PackSheet.document_id.in_(wanted))
            )
        ).scalars()
    )
    read: dict[uuid.UUID, set[DocumentKind]] = {}
    for sheet in sheets:
        # What the sheet was settled as, or failing that what detection read.
        # Never the filename, and never the kind the upload form claimed.
        kind = sheet.document_kind or sheet.detected_kind
        if kind is not None and sheet.included:
            read.setdefault(sheet.document_id, set()).add(kind)

    references = await _references(session, case_id, wanted)
    parsed = await _parsed(session, case_id, wanted)

    return {
        document.id: Arrival(
            document_id=document.id,
            filename=document.filename,
            stated_kind=document.document_kind,
            read_kinds=frozenset(read.get(document.id, ())),
            parsed=parsed.get(document.id, False),
            pack=document.pack,
            references=references.get(document.id, frozenset()),
        )
        for document in documents
    }


async def _parsed(
    session: AsyncSession, case_id: uuid.UUID, document_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, bool]:
    """Whether each document produced a dataset that actually parsed.

    A file that would not parse is not evidence of anything yet, however
    convincing its name. Reported as such rather than counted as an arrival.
    """
    rows = await session.execute(
        select(Dataset).where(Dataset.case_id == case_id, Dataset.document_id.in_(document_ids))
    )
    parsed: dict[uuid.UUID, bool] = {}
    for dataset in rows.scalars():
        ok = dataset.parse_status is ParseStatus.PARSED
        parsed[dataset.document_id] = parsed.get(dataset.document_id, False) or ok
    return parsed


async def _references(
    session: AsyncSession, case_id: uuid.UUID, document_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, frozenset[str]]:
    """The transaction references each document carries.

    Read from the rows the file produced, under the canonical field the
    ingestion layer already maps headers onto. A document whose rows carry no
    reference contributes an empty set, which the matcher reports as
    unmatchable rather than as covering nothing.
    """
    datasets = list(
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.document_id.in_(document_ids))
            )
        ).scalars()
    )
    if not datasets:
        return {}

    by_dataset = {dataset.id: dataset.document_id for dataset in datasets}
    found: dict[uuid.UUID, set[str]] = {}

    register_ids = [d.id for d in datasets if d.kind in REGISTER_DATASETS]
    if register_ids:
        rows = await session.execute(
            select(RegisterRow.dataset_id, RegisterRow.invoice_number).where(
                RegisterRow.dataset_id.in_(register_ids), RegisterRow.invoice_number.is_not(None)
            )
        )
        for dataset_id, reference in rows:
            found.setdefault(by_dataset[dataset_id], set()).add(str(reference).strip())

    evidence_ids = [d.id for d in datasets if d.id not in set(register_ids)]
    if evidence_ids:
        rows = await session.execute(
            select(EvidenceRow.dataset_id, EvidenceRow.data).where(EvidenceRow.dataset_id.in_(evidence_ids))
        )
        for dataset_id, data in rows:
            reference = _reference_in(data or {})
            if reference:
                found.setdefault(by_dataset[dataset_id], set()).add(reference)

    return {document_id: frozenset(refs) for document_id, refs in found.items()}


def _reference_in(data: dict) -> str:
    for key in _REFERENCE_KEYS:
        value = data.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


# --------------------------------------------------------------------- wording
def _why_invalid(unreadable: Sequence[Arrival], wrong: Sequence[Arrival], wanted: str) -> str:
    """Why nothing received can answer this, named specifically enough to fix."""
    parts: list[str] = []
    if wrong:
        named = "; ".join(f"'{a.filename}' was read as {_read_as(a)}" for a in wrong[:3])
        parts.append(
            f"{_count(wrong)} received against this request, but the request asked for "
            f"{wanted.lower()}: {named}."
        )
    if unreadable:
        names = ", ".join(f"'{a.filename}'" for a in unreadable[:3])
        parts.append(
            f"{_count(unreadable)} could not be read at all: {names}. An attachment that will not "
            f"open is not evidence yet, whatever it is called."
        )
    return " ".join(parts)


def _read_as(arrival: Arrival) -> str:
    if not arrival.read_kinds:
        return "nothing identifiable"
    return ", ".join(
        sorted(DOCUMENT_KIND_LABELS.get(kind, kind.value).lower() for kind in arrival.read_kinds)
    )


def _count(arrivals: Sequence[Arrival]) -> str:
    return f"{len(arrivals)} document(s)"
