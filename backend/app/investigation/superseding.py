"""Taking a document out of what a case holds now, without taking it out of the past.

A round pins the dataset versions it read, and every one of those was read out
of documents. Deleting such a document took the round's copy with it - or would
have, had the database not refused: the delete failed on the round's pin, and
the auditor got an error where a file should have gone. And a round whose inputs
could vanish is a round nobody could look back at, which is the whole reason it
pins them.

So a document a round has read is never deleted. It is superseded: by the file
that replaces it, or - where it was taken off with nothing in its place - by
itself. Every read of what the case holds now excludes a superseded document, so
it leaves every current population at once, and it stays where the rounds that
read it still find it. A document no round has read is deleted outright, as it
always was: nothing rests on it, and keeping it would keep a file for no one.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..models import CaseDocument
from .ingestion import discard_document_sheets
from .models import Dataset, EvidenceSubmission, InvestigationRound, PackSheet, RequestItem, RoundInput
from .stages import PLANNING_ROUND, round_label


@dataclass(frozen=True, slots=True)
class TakenOff:
    """What taking one document off the case did."""

    filename: str
    #: The kinds whose populations it left, to be rebuilt without it.
    kinds: frozenset[DocumentKind]
    #: The rounds that read it, for which it is kept. Empty where it was deleted.
    kept_for: tuple[int, ...]


def withdrawn(document: CaseDocument) -> bool:
    """Whether the document was taken off with nothing in its place."""
    return document.superseded_by == document.id


async def rounds_that_read(session: AsyncSession, document_id: uuid.UUID) -> tuple[int, ...]:
    """The rounds that pinned a dataset read out of this document.

    Through the sources a dataset records as well as the one document it is
    filed under: a population spanning three files is filed under the first,
    and the other two were read just as much.
    """
    rows = await session.execute(
        select(InvestigationRound.round_number)
        .join(RoundInput, RoundInput.round_id == InvestigationRound.id)
        .join(Dataset, Dataset.id == RoundInput.dataset_id)
        .where(
            or_(
                Dataset.document_id == document_id,
                Dataset.sources.contains([{"document_id": str(document_id)}]),
            )
        )
        .distinct()
    )
    return tuple(sorted(rows.scalars()))


async def single_kind(session: AsyncSession, document_id: uuid.UUID) -> DocumentKind | None:
    """The one kind a document's sheets were filed under, if there was one.

    What a replacement is expected to be, the way a pack card states the kind
    of a file dropped on it - and checked against the new file's own columns in
    the same way. A workbook that held several kinds states none, and each sheet
    of its replacement is read for what it is.
    """
    kinds = {
        kind
        for kind in (
            await session.execute(
                select(PackSheet.document_kind).where(
                    PackSheet.document_id == document_id, PackSheet.included.is_(True)
                )
            )
        ).scalars()
        if kind is not None
    }
    return next(iter(kinds)) if len(kinds) == 1 else None


async def take_off(
    session: AsyncSession, document: CaseDocument, *, replaced_by: CaseDocument | None = None
) -> TakenOff:
    """Takes a document out of the case's current evidence.

    Kept, superseded, where a round read it; deleted where none did. The kinds
    it fed are returned either way, and are the caller's to rebuild.
    """
    filename = document.filename
    rounds = await rounds_that_read(session, document.id)
    if rounds:
        kinds = frozenset(
            kind
            for kind in (
                await session.execute(
                    select(PackSheet.document_kind).where(PackSheet.document_id == document.id)
                )
            ).scalars()
            if kind is not None
        )
        document.superseded_by = replaced_by.id if replaced_by is not None else document.id
    else:
        kinds = frozenset(await discard_document_sheets(session, document))
        await session.delete(document)
    await session.flush()
    return TakenOff(filename=filename, kinds=kinds, kept_for=rounds)


async def carry_requests(
    session: AsyncSession, replaced: CaseDocument, replacement: CaseDocument
) -> list[RequestItem]:
    """What the replaced file answered, now answered by its replacement too.

    A replacement is the same document again, so it answers what the first one
    answered - and with the first one out of current evidence, a request it
    alone answered would otherwise read as outstanding the moment the update
    arrived. The first file's own submissions stay with it where it is kept, as
    the record of what arrived when.
    """
    items: list[RequestItem] = []
    for submission in (
        await session.execute(
            select(EvidenceSubmission)
            .where(EvidenceSubmission.document_id == replaced.id)
            .order_by(EvidenceSubmission.received_at)
        )
    ).scalars():
        item = await session.get(RequestItem, submission.request_item_id)
        if item is None or any(item.id == seen.id for seen in items):
            continue
        session.add(EvidenceSubmission(request_item_id=item.id, document_id=replacement.id))
        items.append(item)
    await session.flush()
    return items


def kept_message(filename: str, rounds: tuple[int, ...], *, replacement: str | None = None) -> str:
    """What the auditor is told, in the words of what happened to the file."""
    if not rounds:
        return f"{replacement} replaces {filename}." if replacement else f"{filename} was removed."
    which = _rounds(rounds)
    one = len(rounds) == 1
    if replacement:
        return (
            f"{replacement} replaces {filename}. {which} read {filename} and still "
            f"{'shows' if one else 'show'} it as it was; the next round reads {replacement}."
        )
    return (
        f"{filename} is out of the current data. {which} read it, so it is kept for "
        f"{'that round' if one else 'those rounds'} and nothing {'it shows' if one else 'they show'} "
        "changes. The next round runs without it."
    )


def _rounds(rounds: tuple[int, ...]) -> str:
    if len(rounds) == 1:
        return round_label(rounds[0])
    if PLANNING_ROUND in rounds:
        names = [round_label(number) for number in rounds]
        return f"{', '.join(names[:-1])} and {names[-1]}"
    return f"Rounds {', '.join(str(n) for n in rounds[:-1])} and {rounds[-1]}"
