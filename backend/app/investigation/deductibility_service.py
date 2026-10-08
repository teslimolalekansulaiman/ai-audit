"""Reading a purchase register's descriptions, once per wording, for one round.

The module beside this one holds the question. This is what runs it: the
descriptions a case's purchase register carries, minus the ones this taxpayer
already has a reading for, put to the classifier and written back unconfirmed.

It is the same shape as the deposits reader and deliberately so - one store,
one confirm gate, one set of four outcomes - because the thing that made the
old check fail was that the judgement lived in a regular expression instead of
here, and a second bespoke pipeline would be a second thing to get wrong.

What differs is what is worth reading. A statement's credit side is a few dozen
distinct narratives over thousands of rows; a purchase register is closer to one
description per line. The saving is smaller and the argument for asking once is
not the saving - it is that two identical descriptions must not come back with
opposite answers, which is the defect that made the same tuition fee zero-rated
on one sheet and standard-rated on the other.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.investigator import StandInError
from ..ai.sweep import apply_criteria
from ..domain.money import quantise
from ..llm.service import LLMService
from ..models import AuditCase
from . import receipts
from .deductibility import DEDUCTIBILITY_QUESTION, DEDUCTIBILITY_QUESTION_KEY
from .enums import DatasetKind, EventType
from .models import Dataset, RegisterRow


class Outcome(StrEnum):
    """What came of asking for a case's purchases to be read.

    Named rather than left as a count for the reason the deposits are: three of
    the four produce no readings at all, and until they were named a screen
    could not tell "nothing has asked yet" from "there is no register" from
    "they all already have answers" from "no model is connected". Only the last
    is a fault, and only the first resolves itself by waiting.
    """

    READ = "READ"
    #: No purchase register on the case, so there is nothing to read.
    NO_REGISTER = "NO_REGISTER"
    #: Every description already carries a reading, from this case or an earlier one.
    NOTHING_OUTSTANDING = "NOTHING_OUTSTANDING"
    #: The adapter returned its offline placeholder. Nothing was read, and the
    #: check that needs these readings falls back to a word list that reports
    #: The model layer did not deliver a readable answer. Two faults share
    #: this bucket because the screen treats them alike - both mean nothing
    #: was read - but the reason line says which: the offline adapter
    #: answered, or a model answered and what came back could not be read.
    #: They are fixed in different places, so the distinction is carried in
    #: words rather than a second value the frontend would not flag.
    NO_MODEL = "NO_MODEL"


async def run(session: AsyncSession, llm: LLMService, case_id: uuid.UUID) -> dict:
    """Reads this case's unanswered descriptions, and records what came of it."""
    from .service import record_event

    outcome = await _read(session, llm, case_id)
    await record_event(
        session,
        case_id=case_id,
        event_type=EventType.PURCHASES_READ,
        title=(
            f"{outcome.get('read', 0)} purchase description(s) read"
            if outcome.get("outcome") == Outcome.READ
            else "The purchases were not read"
        ),
        detail={str(key): str(value) for key, value in outcome.items()},
        actor="System",
    )
    return outcome


async def _read(session: AsyncSession, llm: LLMService, case_id: uuid.UUID) -> dict:
    """Reads whatever descriptions this case carries and nobody has answered yet."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await _purchase_rows(session, case_id)
    if not rows:
        return {
            "ran": False,
            "outcome": Outcome.NO_REGISTER.value,
            "reason": "No purchase register is attached to this case.",
            "read": 0,
            "wordings": 0,
        }

    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_OUTSTANDING.value,
            "read": 0,
            "wordings": len(wordings),
            "awaiting_review": len(held.awaiting),
            "reason": "Every description on this register already has a reading.",
        }

    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            DEDUCTIBILITY_QUESTION,
            receipts.as_lines(outstanding),
            await receipts.activities(session, case.taxpayer_id),
        )
    except StandInError as error:
        return {
            "ran": False,
            "outcome": Outcome.NO_MODEL.value,
            "read": 0,
            "wordings": len(wordings),
            "outstanding": len(outstanding),
            "awaiting_review": len(held.awaiting),
            "reason": (
                # Which of the two, rather than the rarer one for both.
                # A model that answered unreadably and no model at all send
                # an operator to different places, and reporting the second
                # for the first means checking a gateway that is working.
                (
                    "No model is connected, so the purchase descriptions cannot be read. "
                    "Until one is, the check that needs these readings falls back on "
                    "a list of English words and reports how much of the register it "
                    "could not classify."
                )
                if error.stand_in
                else (
                    "A model was called and answered, but what came back could not be "
                    "read, so the purchase descriptions were not classified. "
                    f"{error}"
                )
            ),
        }

    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    unanswered = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None:
            continue
        # A reading nobody answered is not a reading, and storing it would be
        # the false pass rule 2 exists to prevent - one layer up. A stored
        # reading is what `unread` skips and what `record` refuses to
        # overwrite, so an UNCLEAR written because nothing came back would
        # claim the wording had been read and no later round would ever ask
        # again. Left unstored it stays outstanding, which is what it is.
        if not getattr(verdict, "answered", True):
            unanswered += 1
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            DEDUCTIBILITY_QUESTION_KEY,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1

    after = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY)
    return {
        "ran": True,
        "outcome": Outcome.READ.value,
        "read": written,
        "wordings": len(wordings),
        "outstanding": len(outstanding),
        "awaiting_review": len(after.awaiting),
        "lines": len(rows),
        # What nothing answered for, even after asking again. Counted and said
        # out loud: a silent shortfall between "67 outstanding" and "37 read"
        # is the kind of gap an auditor discovers by subtracting.
        "unanswered": unanswered,
        "reason": (
            f"{written} of {len(outstanding)} unread description(s) were read, and are waiting "
            "for you to agree or change them."
            + (
                f" {unanswered} came back with no answer even after asking again, and are "
                "still outstanding - nothing was recorded for them."
                if unanswered
                else ""
            )
        ),
    }


def _prompt_version() -> str:
    from ..ai import prompts

    return prompts.LINE_CLASSIFICATION.version


async def wordings(session: AsyncSession, case_id: uuid.UUID) -> list[receipts.Wording]:
    """Every distinct description this case's purchase registers carry."""
    return receipts.distinct(await _purchase_rows(session, case_id))


async def _purchase_rows(session: AsyncSession, case_id: uuid.UUID) -> list[RegisterRow]:
    """Every line of every current purchase register the case holds."""
    datasets = (
        (
            await session.execute(
                select(Dataset.id).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.PURCHASE_REGISTER,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not datasets:
        return []
    return list(
        (
            await session.execute(
                select(RegisterRow)
                .where(RegisterRow.dataset_id.in_(list(datasets)))
                .order_by(RegisterRow.dataset_id, RegisterRow.row_number)
            )
        )
        .scalars()
        .all()
    )


async def _last_read(session: AsyncSession, case_id: uuid.UUID) -> dict | None:
    """The most recent attempt to read this case's purchases, or None."""
    from .models import InvestigationEvent

    event = await session.scalar(
        select(InvestigationEvent)
        .where(
            InvestigationEvent.case_id == case_id,
            InvestigationEvent.event_type == EventType.PURCHASES_READ,
        )
        .order_by(InvestigationEvent.occurred_at.desc())
        .limit(1)
    )
    if event is None:
        return None
    detail = dict(event.detail or {})
    return {
        "outcome": detail.get("outcome", ""),
        "reason": detail.get("reason", ""),
        "read": detail.get("read", "0"),
        "at": event.occurred_at.isoformat() if event.occurred_at else "",
    }


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """The readings for this case, for the screen that settles them.

    One row per description, with how many lines carry it, what they come to
    and what input tax rides on them - because the argument an auditor will have
    is about the money, and thirty descriptions sorted by what they cost is a
    different screen from thirty sorted by accident.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await _purchase_rows(session, case_id)
    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY)

    described = []
    for wording in wordings:
        read = held.readings.get(wording.key)
        described.append(
            {
                "key": wording.key,
                "wording": wording.text,
                "lines": wording.count,
                "amount": str(quantise(_sum(wording.rows, "amount_excl_vat"))),
                "vat": str(quantise(_sum(wording.rows, "vat_charged"))),
                "label": read.label.value if read else "",
                "reason": read.reason if read else "",
                "confirmed": bool(read and read.confirmed),
            }
        )

    # Ordered by the input tax riding on each, because that is the order an
    # auditor wants to argue in: the medical-insurance contract before the
    # coffee-machine refill, whatever order the register happens to list them.
    described.sort(key=lambda row: abs(Decimal(row["vat"])), reverse=True)
    return {
        "wordings": described,
        "awaiting_review": sum(1 for row in described if row["label"] and not row["confirmed"]),
        "unread": sum(1 for row in described if not row["label"]),
        # The figure the whole gap was about: what the check cannot speak to
        # until these are settled. A register with nothing read is not a
        # register with nothing in it.
        "not_classified": sum(1 for row in described if not row["confirmed"]),
        "last_read": await _last_read(session, case_id),
    }


async def pending(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many distinct descriptions are waiting on the auditor.

    Counted without calling a model, because the screens that show this number
    are drawn on every page load and a count that costs a model call would
    either be dropped or make the page wait on one.

    Unread and read-but-unconfirmed are both counted, and that is the point.
    They are different states of the same thing - a decision this check needs
    and does not have - and only one of them was ever surfaced, so a register
    where nothing had been read reported nobody waiting on anything.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return 0
    rows = await _purchase_rows(session, case_id)
    if not rows:
        return 0
    held = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION_KEY)
    waiting = 0
    for wording in receipts.distinct(rows):
        read = held.readings.get(wording.key)
        if read is None or not read.confirmed:
            waiting += 1
    return waiting


def _sum(rows, field: str) -> Decimal:
    total = Decimal("0.00")
    for row in rows:
        value = getattr(row, field, None)
        if value is not None:
            total += value
    return total
