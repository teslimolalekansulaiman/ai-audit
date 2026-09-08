"""The gate a model's reading of an email stands behind before it counts.

`app.ai.asked_for` already refuses to let a fabricated item through: every item
a model returns must quote words that are actually in the email, or it is
discarded before it ever reaches here. That catches the model *inventing* a
request. It does nothing about the model *misreading* a real one - taking "the
sales register" to mean the general ledger, or missing that a sentence lists
three things rather than one - and no amount of matching against the source
text can catch that, because the misreading quotes real words correctly.

So a second gate sits behind the first, the same shape as the one the column
mapper and the sheet-kind detector already stand behind: the model proposes,
an auditor reviews it against the email - keep, edit or drop each item - and
only what they confirm ever reaches the completeness comparison. Read but
unconfirmed is not a state the comparison can use; it is exactly the ambiguity
the gate exists to remove.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.asked_for import AskedForItem, read_asked_for
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from . import schemas as S
from .enums import REQUEST_KINDS, CorrespondenceStatus
from .models import Correspondence, CorrespondenceAskReading

__all__ = ["confirm", "pending", "propose", "reading_out"]


async def _letters(session: AsyncSession, case_id: uuid.UUID) -> list[Correspondence]:
    """The same population completeness.py reads asks from. Kept in step with it."""
    rows = await session.execute(
        select(Correspondence)
        .where(
            Correspondence.case_id == case_id,
            Correspondence.status == CorrespondenceStatus.SENT,
            Correspondence.kind.in_(REQUEST_KINDS),
        )
        .order_by(Correspondence.created_at)
    )
    return list(rows.scalars())


async def _reading_for(
    session: AsyncSession, correspondence_id: uuid.UUID
) -> CorrespondenceAskReading | None:
    return await session.scalar(
        select(CorrespondenceAskReading).where(
            CorrespondenceAskReading.correspondence_id == correspondence_id
        )
    )


def _item_dict(item: AskedForItem) -> dict:
    return {
        "what": item.what,
        "quote": item.quote,
        "document_kind": item.document_kind.value if item.document_kind else None,
    }


async def propose(
    session: AsyncSession, case_id: uuid.UUID, correspondence_id: uuid.UUID, *, agent, case_number: str
) -> CorrespondenceAskReading:
    """Reads one letter with the model, and stores the proposal.

    A no-op once confirmed: the point of confirming is that the model's answer
    stops being live. Re-proposing an unconfirmed reading is fine and expected
    - the model may have been unreachable the first time, or a better one may
    since have been configured - and simply replaces what was there, since
    nobody has acted on it yet.
    """
    letter = await session.get(Correspondence, correspondence_id)
    if letter is None or letter.case_id != case_id:
        raise ValueError("No such letter on this case.")

    existing = await _reading_for(session, correspondence_id)
    if existing is not None and existing.confirmed:
        return existing

    reading = await read_asked_for(agent, case_number=case_number, subject=letter.subject, body=letter.body)

    record = existing or CorrespondenceAskReading(case_id=case_id, correspondence_id=correspondence_id)
    record.read = reading.read
    record.reason = reading.reason
    record.proposed_items = [_item_dict(item) for item in reading.items]
    record.discarded = reading.discarded
    record.unclassified = reading.unclassified
    record.updated_at = datetime.now(UTC)
    if existing is None:
        session.add(record)
    await session.flush()
    return record


async def pending(session: AsyncSession, case_id: uuid.UUID, *, agent, case_number: str) -> list[dict]:
    """Every request letter with its reading, proposing one where none exists yet.

    Auto-proposed rather than left for the auditor to trigger by hand: a
    review screen with a "read this" button on every row is a worse version of
    a screen that already shows what there is to review. Confirming remains a
    separate, explicit act - this only ever populates the proposal.
    """
    out = []
    for letter in await _letters(session, case_id):
        reading = await _reading_for(session, letter.id)
        if reading is None:
            reading = await propose(session, case_id, letter.id, agent=agent, case_number=case_number)
        out.append({"letter": letter, "reading": reading})
    return out


async def confirm(
    session: AsyncSession,
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    *,
    items: list[dict],
    confirmed_by: str,
) -> CorrespondenceAskReading:
    """Records what the auditor kept, in the words they left it in.

    ``items`` comes from the client and is trusted no further than any other
    request body: the document kind is re-validated against the real
    catalogue, and nothing here re-checks a quote against the email, because
    an auditor editing "the sales register" to "the sales register and the
    credit note log" is exactly the correction this gate exists to allow. What
    stays enforced is only what the auditor themselves cannot get wrong by
    typing: a kind that is not one of ours is dropped to none rather than
    stored as though it were.
    """
    record = await _reading_for(session, correspondence_id)
    if record is None or record.case_id != case_id:
        raise ValueError("No reading has been proposed for this letter yet.")

    cleaned = []
    for entry in items:
        what = str(entry.get("what") or "").strip()
        if not what:
            continue
        kind_raw = str(entry.get("document_kind") or "").strip().upper()
        kind = kind_raw if kind_raw in DocumentKind.__members__ else None
        cleaned.append(
            {"what": what[:300], "quote": str(entry.get("quote") or "").strip(), "document_kind": kind}
        )

    record.confirmed_items = cleaned
    record.confirmed_by = confirmed_by
    record.confirmed_at = datetime.now(UTC)
    record.updated_at = record.confirmed_at

    from .enums import EventType
    from .service import record_event

    # The confirmation is the step, not the reading. Nothing a model reads out
    # of an email counts against the completeness answer until this happens,
    # so this is the moment the case gained an ask - and the history has to be
    # able to say when a green completeness screen started being possible.
    letter = await session.get(Correspondence, correspondence_id)
    await record_event(
        session,
        case_id=case_id,
        round_number=letter.round_number if letter else None,
        event_type=EventType.READING_CONFIRMED,
        title=f"Confirmed what was asked for: {letter.subject if letter else 'a recorded email'}",
        detail={"items": len(cleaned), "read_from": "an email sent to the taxpayer"},
        actor=confirmed_by or "Auditor",
    )
    await session.flush()
    return record


def _item_out(entry: dict) -> S.AskReadingItemOut:
    kind = entry.get("document_kind")
    parsed = DocumentKind(kind) if kind else None
    return S.AskReadingItemOut(
        what=entry.get("what", ""),
        quote=entry.get("quote", ""),
        document_kind=kind,
        document_label=DOCUMENT_KIND_LABELS.get(parsed, "") if parsed else "",
    )


def reading_out(letter: Correspondence, reading: CorrespondenceAskReading | None) -> S.AskReadingOut:
    reading = reading or CorrespondenceAskReading(read=False, reason="Not yet read.")
    return S.AskReadingOut(
        correspondence_id=letter.id,
        subject=letter.subject,
        sent_at=letter.sent_at,
        read=reading.read,
        reason=reading.reason,
        proposed_items=[_item_out(item) for item in (reading.proposed_items or [])],
        discarded=reading.discarded,
        unclassified=reading.unclassified,
        confirmed=reading.confirmed,
        confirmed_items=(
            [_item_out(item) for item in reading.confirmed_items]
            if reading.confirmed_items is not None
            else None
        ),
        confirmed_by=reading.confirmed_by,
        confirmed_at=reading.confirmed_at,
    )
