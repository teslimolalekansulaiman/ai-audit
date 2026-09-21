"""Putting one question to one population, once per wording, for one round.

The pipeline every semantic check on this platform shares: take the rows,
reduce them to the distinct wordings they carry, drop the ones this taxpayer
already has an answer for, put the rest to the classifier, and write back what
came of it - unconfirmed, because nothing counts until an auditor agrees it.

It was written twice before this, once for the purchase register and once for a
bank statement's credit side, and rules 16, 24 and 26 would have made it five.
That is not a tidiness argument. The defect this whole layer exists to correct
was a judgement living somewhere it should not have been - a regular expression
of seven English words, reporting a pass over seventy-eight Arabic lines it had
not read - and five pipelines are five places for the next one to hide.

What varies is the question and the rows, and both arrive as arguments. What
does not vary is the part worth guarding: one reading per wording so two
identical descriptions cannot come back with opposite answers, a confirm gate
so nothing a model proposed counts on its own, and a line that came back with
no answer at all left unstored so a later round asks again instead of finding
it already "read".
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.criteria import Criteria
from ..ai.investigator import StandInError
from ..ai.sweep import apply_criteria
from ..llm.service import LLMService
from ..models import AuditCase
from . import receipts
from .populations import Population, rows_of


class Outcome(StrEnum):
    """What came of asking for a population to be read.

    Named rather than left as a count, because three of the four produce no
    readings at all and until they were named a screen could not tell "nothing
    has asked yet" from "there is nothing to read" from "they all already have
    answers" from "no model is connected". Only the last is a fault, and only
    the first resolves itself by waiting.
    """

    READ = "READ"
    #: The case holds none of these rows, so there is nothing to read.
    NOTHING_TO_READ = "NOTHING_TO_READ"
    #: Every wording already carries a reading, from this case or an earlier one.
    NOTHING_OUTSTANDING = "NOTHING_OUTSTANDING"
    #: The model layer did not deliver a readable answer. Two faults share this
    #: bucket because the screen treats them alike - both mean nothing was read
    #: - but the reason line says which: the offline adapter answered, or a
    #: model answered and what came back could not be read. They are fixed in
    #: different places, so the distinction is carried in words rather than a
    #: second value the frontend would not flag.
    NO_MODEL = "NO_MODEL"


async def run(
    session: AsyncSession,
    llm: LLMService,
    case_id: uuid.UUID,
    question: Criteria,
    population: Population,
) -> dict:
    """Reads whatever wordings this population carries and nobody has answered."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await rows_of(session, case_id, population)
    if not rows:
        return {
            "ran": False,
            "outcome": Outcome.NOTHING_TO_READ.value,
            "reason": population.absent,
            "read": 0,
            "wordings": 0,
        }

    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, question.label)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_OUTSTANDING.value,
            "read": 0,
            "wordings": len(wordings),
            "awaiting_review": len(held.awaiting),
            "reason": "Every description in this population already has a reading.",
        }

    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            question,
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
                # Which of the two, rather than the rarer one for both. A model
                # that answered unreadably and no model at all send an operator
                # to different places, and reporting the second for the first
                # means checking a gateway that is working.
                (
                    f"No model is connected, so {population.label.lower()} cannot be read. "
                    "Until one is, the check that needs these readings reports how much of "
                    "the population it could not classify."
                )
                if error.stand_in
                else (
                    "A model was called and answered, but what came back could not be read, "
                    f"so {population.label.lower()} were not classified. {error}"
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
            question.label,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1

    after = await receipts.held_for(session, case.taxpayer_id, question.label)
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


async def view(session: AsyncSession, case_id: uuid.UUID, question: Criteria, population: Population) -> dict:
    """The readings for this case, for the screen that settles them.

    One row per wording, with how many lines carry it, what they come to and
    what tax rides on them - because the argument an auditor will have is about
    the money, and thirty descriptions sorted by what they cost is a different
    screen from thirty sorted by accident.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await rows_of(session, case_id, population)
    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, question.label)

    described = []
    for wording in wordings:
        read = held.readings.get(wording.key)
        money = population.money(wording.rows)
        described.append(
            {
                "key": wording.key,
                "wording": wording.text,
                "lines": wording.count,
                "amount": str(money.amount),
                "vat": str(money.tax),
                "label": read.label.value if read else "",
                "reason": read.reason if read else "",
                "confirmed": bool(read and read.confirmed),
            }
        )

    # Ordered by the tax riding on each, because that is the order an auditor
    # wants to argue in: the medical-insurance contract before the
    # coffee-machine refill, whatever order the file happens to list them.
    described.sort(key=lambda row: abs(Decimal(row["vat"])), reverse=True)
    return {
        "wordings": described,
        "awaiting_review": sum(1 for row in described if row["label"] and not row["confirmed"]),
        "unread": sum(1 for row in described if not row["label"]),
        "not_classified": sum(1 for row in described if not row["confirmed"]),
        "lines": len(rows),
    }


async def pending(
    session: AsyncSession, case_id: uuid.UUID, question: Criteria, population: Population
) -> int:
    """How many distinct wordings are waiting on the auditor.

    Unread and read-but-unconfirmed are both decisions this case needs and does
    not have, so both count. A screen that counted only the second reported
    nobody waiting on anything over a register nothing had looked at.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return 0
    rows = await rows_of(session, case_id, population)
    if not rows:
        return 0
    held = await receipts.held_for(session, case.taxpayer_id, question.label)
    waiting = 0
    for wording in receipts.distinct(rows):
        read = held.readings.get(wording.key)
        if read is None or not read.confirmed:
            waiting += 1
    return waiting


def _prompt_version() -> str:
    from ..ai import prompts

    return prompts.LINE_CLASSIFICATION.version


__all__ = ["Outcome", "pending", "run", "view"]
