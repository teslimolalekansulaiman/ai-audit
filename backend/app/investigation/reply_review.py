"""The gate a model's reading of the taxpayer's reply stands behind.

The mirror of :mod:`ask_review`, one direction over, and it exists for the same
reason. ``app.ai.reply`` already refuses to let a fabricated answer through:
every item must quote words that are in the reply and name an ask that was
actually made, or it is discarded before it reaches here. That catches the model
*inventing*. It does nothing about the model *misreading* - taking "we will send
the ledger next week" as an answer to the question about output tax - and no
amount of matching against the source text can, because the misreading quotes
real words correctly.

So an auditor sees what the model made of the reply, keeps, edits or drops each
line, and only what they confirm ever reaches the comparison.

One thing this module has that the outbound one does not: the model has to be
told what was asked. A reply read against nothing can only be summarised, and a
summary is not something the completeness screen can act on. The list comes from
:func:`completeness.assess`, which is the same list the ledger shows - so an
item the auditor confirms names a row they can see.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.reply import MAX_NOTES, STANCE_LABELS, ReplyItem, ReplyNote, Stance, read_reply
from ..models import CaseDocument
from . import schemas as S
from .completeness import ASK_STATE_LABELS, AskState, assess
from .enums import CorrespondenceType
from .models import Correspondence, CorrespondenceReplyReading

__all__ = ["Catalogue", "catalogue", "confirm", "pending", "propose", "reading_out"]


async def _replies(session: AsyncSession, case_id: uuid.UUID) -> list[Correspondence]:
    """The same population completeness.py reads answers from. Kept in step with it."""
    rows = await session.execute(
        select(Correspondence)
        .where(
            Correspondence.case_id == case_id,
            Correspondence.kind == CorrespondenceType.TAXPAYER_REPLY,
        )
        .order_by(Correspondence.created_at)
    )
    return list(rows.scalars())


async def _reading_for(
    session: AsyncSession, correspondence_id: uuid.UUID
) -> CorrespondenceReplyReading | None:
    return await session.scalar(
        select(CorrespondenceReplyReading).where(
            CorrespondenceReplyReading.correspondence_id == correspondence_id
        )
    )


@dataclass(frozen=True, slots=True)
class Catalogue:
    """What this taxpayer was asked for, in the three shapes this module needs.

    Built from one comparison rather than three. Every caller here needs the
    same list, and running :func:`completeness.assess` once per reply on a case
    with five of them was five full comparisons for one answer.
    """

    #: A1..An against the words the model reads. Short handles rather than the
    #: keys themselves, because an ask's key is a flattened sentence and a model
    #: asked to reproduce one exactly will eventually mistype it.
    prompt: dict[str, str]
    #: A1..An against the ask key each stands for. Nothing is ever stored under
    #: a positional handle - the position is an artefact of this call.
    keys: dict[str, str]
    #: Ask key against where that ask stands right now. The reading is proposed
    #: against a moment, and the case moves on: a file that has since arrived
    #: settles what "we will send the rest" was about, and that is a fact about
    #: the case rather than a re-reading of the words.
    states: dict[str, AskState]
    #: Ask key against the words an auditor reads, for rendering back.
    labels: dict[str, str]


async def catalogue(session: AsyncSession, case_id: uuid.UUID) -> Catalogue:
    """What this taxpayer was asked for, keyed the way the ledger keys it.

    Every ask, not only the outstanding ones. A reply that confirms something
    already received - "the register we sent on 4 August covers the full year" -
    is worth reading onto that row, and a model told only about what is missing
    would have nowhere to put it.

    The state travels in the prompt text because it changes what the model is
    looking at: told that a schedule is outstanding, "we will send it next week"
    is the sentence that matters.
    """
    asked = (await assess(session, case_id)).asked
    prompt, keys, labels, states = {}, {}, {}, {}
    for index, item in enumerate(asked, start=1):
        handle = f"A{index}"
        # Every ask says where it stands, the arrived ones included. It used to
        # be marked only when something was outstanding, so "already here" was
        # written as the absence of a marker - which a reader has to notice is
        # missing to read at all. A reply saying they will send the rest is
        # then being scoped against a list where two of the five say nothing.
        prompt[handle] = f"{item.what} [{ASK_STATE_LABELS[item.state]}]"
        keys[handle] = item.key
        labels[item.key] = item.what
        states[item.key] = item.state
    return Catalogue(prompt=prompt, keys=keys, labels=labels, states=states)


def _item_dict(item: ReplyItem, keys: dict[str, str]) -> dict:
    return {"ask": keys.get(item.ask, item.ask), "stance": item.stance.value, "quote": item.quote}


def _note_dict(note: ReplyNote) -> dict:
    return {"note": note.note, "quote": note.quote}


async def propose(
    session: AsyncSession,
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    *,
    agent,
    case_number: str,
    asks: Catalogue | None = None,
) -> CorrespondenceReplyReading:
    """Reads one reply with the model, against the asks, and stores the proposal.

    A no-op once confirmed: the point of confirming is that the model's answer
    stops being live. Re-proposing an unconfirmed reading is fine and expected -
    the model may have been unreachable, or an ask may since have been confirmed
    that this reply plainly answers - and simply replaces what was there.
    """
    reply = await session.get(Correspondence, correspondence_id)
    if reply is None or reply.case_id != case_id:
        raise ValueError("No such reply on this case.")
    if reply.kind is not CorrespondenceType.TAXPAYER_REPLY:
        raise ValueError("That correspondence is a letter to the taxpayer, not a reply from them.")

    existing = await _reading_for(session, correspondence_id)
    if existing is not None and existing.confirmed:
        return existing

    asks = asks or await catalogue(session, case_id)
    reading = await read_reply(
        agent, case_number=case_number, subject=reply.subject, body=reply.body, asks=asks.prompt
    )

    record = existing or CorrespondenceReplyReading(case_id=case_id, correspondence_id=correspondence_id)
    record.read = reading.read
    record.reason = reading.reason
    record.proposed_items = [_item_dict(item, asks.keys) for item in reading.items]
    record.proposed_notes = [_note_dict(note) for note in reading.notes]
    record.discarded = reading.discarded
    record.unmatched = reading.unmatched
    record.updated_at = datetime.now(UTC)
    if existing is None:
        session.add(record)
    await session.flush()
    return record


async def _last_arrival(session: AsyncSession, case_id: uuid.UUID) -> datetime | None:
    """When the most recent document was put on this case.

    The one event that can make a reading of a reply out of date without anybody
    editing it: the reply says a document is coming, and then it comes.
    """
    return await session.scalar(
        select(func.max(CaseDocument.uploaded_at)).where(CaseDocument.case_id == case_id)
    )


async def pending(session: AsyncSession, case_id: uuid.UUID, *, agent, case_number: str) -> list[dict]:
    """Every recorded reply with its reading, proposing one where none exists yet.

    Auto-proposed for the same reason the outbound readings are: a review screen
    with a "read this" button on every row is a worse version of a screen that
    already shows what there is to review. Confirming stays a separate act.

    **And re-proposed where the case has moved under it.** A reading is made
    against the asks as they stood, and a sentence covering several of them at
    once - they will send the rest next week - means something different once
    two of them have arrived. Read once and left, it goes on describing a case
    that no longer exists.

    Bounded by the one thing that can invalidate it rather than by a timer: a
    document arriving after the reading was made. That is at most one call per
    reply per upload, not one per time somebody opens the screen. A confirmed
    reading is never re-proposed, here or anywhere - confirming is what stops
    the model's answer being live.
    """
    replies = await _replies(session, case_id)
    if not replies:
        return []

    asks = await catalogue(session, case_id)
    arrived = await _last_arrival(session, case_id)
    out = []
    for reply in replies:
        reading = await _reading_for(session, reply.id)
        stale = (
            reading is not None
            and not reading.confirmed
            and arrived is not None
            and reading.updated_at is not None
            and reading.updated_at < arrived
        )
        if reading is None or stale:
            reading = await propose(
                session, case_id, reply.id, agent=agent, case_number=case_number, asks=asks
            )
        out.append({"reply": reply, "reading": reading, "asks": asks})
    return out


async def confirm(
    session: AsyncSession,
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    *,
    items: list[dict],
    notes: list[dict] | None = None,
    confirmed_by: str,
) -> CorrespondenceReplyReading:
    """Records what the auditor kept, in the words they left it in.

    ``items`` is trusted no further than any other request body. Two things are
    re-checked because an auditor cannot get them wrong by typing: a stance
    outside the four is dropped to the one that claims least, and an ask that is
    not on this case is refused rather than stored as though it were - a
    confirmed answer pointing at nothing would be invisible on every screen.

    The quote is deliberately not re-verified. An auditor correcting the model's
    reading is the whole point of this gate, and a check that forbade them
    editing the words would be enforcing the model's answer over theirs.
    """
    record = await _reading_for(session, correspondence_id)
    if record is None or record.case_id != case_id:
        raise ValueError("No reading has been proposed for this reply yet.")

    known = set((await catalogue(session, case_id)).labels)
    cleaned = []
    for entry in items:
        ask = str(entry.get("ask") or "").strip()
        quote = str(entry.get("quote") or "").strip()
        if ask not in known or not quote:
            continue
        try:
            stance = Stance(str(entry.get("stance") or "").strip().upper())
        except ValueError:
            stance = Stance.ADDRESSED
        cleaned.append({"ask": ask, "stance": stance.value, "quote": quote})

    # A note settles nothing, so nothing about it is validated beyond it having
    # words in it. Capped for the same reason the reader caps them: a list an
    # auditor stops reading is worse than no list.
    record.confirmed_items = cleaned
    record.confirmed_notes = [
        {"note": str(entry.get("note") or "").strip()[:300], "quote": str(entry.get("quote") or "").strip()}
        for entry in (notes or [])
        if str(entry.get("note") or "").strip() and str(entry.get("quote") or "").strip()
    ][:MAX_NOTES]
    record.confirmed_by = confirmed_by
    record.confirmed_at = datetime.now(UTC)
    record.updated_at = record.confirmed_at

    from .enums import EventType
    from .service import record_event

    reply = await session.get(Correspondence, correspondence_id)
    await record_event(
        session,
        case_id=case_id,
        round_number=reply.round_number if reply else None,
        event_type=EventType.READING_CONFIRMED,
        title=f"Confirmed the taxpayer's reply: {reply.subject if reply else 'a recorded reply'}",
        detail={
            "answers": len(cleaned),
            "also_raised": len(record.confirmed_notes or []),
            "read_from": "a reply from the taxpayer",
        },
        actor=confirmed_by or "Auditor",
    )
    await session.flush()
    return record


def _note_out(entry: dict) -> S.ReplyNoteOut:
    return S.ReplyNoteOut(
        note=str(entry.get("note") or ""),
        quote=str(entry.get("quote") or ""),
    )


def _overtaken(stance: Stance, state: AskState | None) -> str:
    """Why the case has moved past this line, or "" where it has not.

    One case, and it is the one an auditor would otherwise have to catch by
    eye: the taxpayer said a document was coming, and it is now here. The words
    were true when they were written and the reading of them is correct; what
    has changed is the case, so the line is shown and not deleted - the auditor
    decides whether the promise was about this file or another one.

    Deliberately not extended to a file that came back incomplete. A schedule
    that arrived a column short is exactly what "we will send the rest" can be
    about, and calling that settled would discard the sentence that explains
    the shortfall. Received is received; incomplete is still outstanding.
    """
    if stance is not Stance.SENDING or state is not AskState.RECEIVED:
        return ""
    return (
        "This was read as a promise to send something, and what was asked for has since "
        "arrived. Keep it only if they were promising a further document."
    )


def _item_out(
    entry: dict, asks: dict[str, str], states: dict[str, AskState] | None = None
) -> S.ReplyReadingItemOut:
    raw = str(entry.get("stance") or "")
    try:
        stance = Stance(raw.upper())
    except ValueError:
        stance = Stance.ADDRESSED
    key = str(entry.get("ask") or "")
    overtaken = _overtaken(stance, (states or {}).get(key))
    return S.ReplyReadingItemOut(
        ask=key,
        ask_label=asks.get(key, ""),
        stance=stance.value,
        stance_label=STANCE_LABELS[stance],
        quote=str(entry.get("quote") or ""),
        overtaken=bool(overtaken),
        overtaken_reason=overtaken,
    )


def reading_out(
    reply: Correspondence,
    reading: CorrespondenceReplyReading | None,
    asks: dict[str, str],
    states: dict[str, AskState] | None = None,
) -> S.ReplyReadingOut:
    """One reply and its reading, with each item named for the ask it points at.

    ``asks`` maps an ask's key to the words an auditor reads. Passed in rather
    than looked up, so a screen listing five replies runs the comparison once.
    """
    reading = reading or CorrespondenceReplyReading(read=False, reason="Not yet read.")
    return S.ReplyReadingOut(
        correspondence_id=reply.id,
        subject=reply.subject,
        sender=reply.recipient,
        received_at=reply.sent_at,
        read=reading.read,
        reason=reading.reason,
        proposed_items=[_item_out(item, asks, states) for item in (reading.proposed_items or [])],
        proposed_notes=[_note_out(note) for note in (reading.proposed_notes or [])],
        discarded=reading.discarded,
        unmatched=reading.unmatched,
        confirmed=reading.confirmed,
        confirmed_items=(
            [_item_out(item, asks, states) for item in reading.confirmed_items]
            if reading.confirmed_items is not None
            else None
        ),
        confirmed_notes=(
            [_note_out(note) for note in reading.confirmed_notes]
            if reading.confirmed_notes is not None
            else None
        ),
        confirmed_by=reading.confirmed_by,
        confirmed_at=reading.confirmed_at,
    )
