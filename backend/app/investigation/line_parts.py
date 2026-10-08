"""A bank credit in parts, placed by the auditor.

A reading is about words, and rule 22 places a credit by the reading of its
wording. One credit can be two things its words do not separate: a deposit
maturing comes back with its interest in one line, and the principal is the
taxpayer's own money returning while the interest is consideration for a
supply. No reading of the wording can put that line on both sides of the
comparison, so it was read as unclear and stayed on neither - and the interest
it carried could not be compared or asked about.

So the auditor divides it. Each part carries an amount and the answer a reading
gives - a supply in the trade or outside it, one of the exclusions, or could
not tell - and the comparison places each part exactly as it places a line,
the ownership test on a claimed transfer included. Three things are checked
here, in Python, before anything is stored: the line is a credit on one of the
case's current statements, every part is a positive amount in riyals and
halalas, and the parts add to the credit exactly. A division that does not
account for the whole line would put money on a side of the comparison nobody
placed it on.

One part is allowed. It is the line placed on its own, apart from the reading
of its wording - one of five identical narratives that is not what the other
four are.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.criteria import Label
from ..domain.money import ZERO, quantise
from ..rules.registry import LinePart
from . import receipts
from .enums import DatasetKind
from .models import BankLine, BankLinePart, Dataset

#: More than this is not a division of a credit, it is a ledger.
MOST_PARTS = 20

_CENT = Decimal("0.01")


class Refused(ValueError):
    """A division that cannot be stored, with the reason in words."""


@dataclass(frozen=True, slots=True)
class Part:
    """One part as the auditor states it."""

    amount: Decimal
    label: Label
    disqualifier: str = ""
    engaged_under: str = ""
    account_reference: str = ""
    reason: str = ""


async def credit(session: AsyncSession, case_id: uuid.UUID, line_id: uuid.UUID) -> BankLine | None:
    """The credit, where it is one on a statement the case currently holds."""
    line = await session.scalar(
        select(BankLine)
        .join(Dataset, Dataset.id == BankLine.dataset_id)
        .where(
            BankLine.id == line_id,
            Dataset.case_id == case_id,
            Dataset.kind == DatasetKind.BANK_STATEMENT,
            Dataset.is_current.is_(True),
        )
    )
    if line is None or (line.deposit_amount or ZERO) <= ZERO:
        return None
    return line


def checked(line: BankLine, parts: Sequence[Part]) -> list[Part]:
    """The parts, refused in words where they do not divide this credit."""
    if not parts:
        raise Refused("A division needs at least one part.")
    if len(parts) > MOST_PARTS:
        raise Refused(f"A credit is divided into {MOST_PARTS} parts at most.")
    question = receipts.RECEIPT_QUESTION
    found: list[Part] = []
    for number, part in enumerate(parts, start=1):
        amount = part.amount
        if amount <= ZERO:
            raise Refused(f"Part {number} is not a positive amount.")
        if amount != amount.quantize(_CENT):
            raise Refused(f"Part {number} is not an amount in riyals and halalas.")
        under = (part.disqualifier or "").strip().upper()
        business = (part.engaged_under or "").strip().upper()
        if part.label in (Label.NOT_ENGAGED, Label.EXCLUDED):
            if under and under not in question.keys:
                raise Refused(f"Part {number}: {under!r} is not one of {', '.join(question.keys)}.")
            business = ""
        elif part.label is Label.ENGAGES:
            if business and business not in question.limb_keys:
                raise Refused(f"Part {number}: {business!r} is not one of {', '.join(question.limb_keys)}.")
            under = ""
        else:
            under = business = ""
        found.append(
            Part(
                amount=quantise(amount),
                label=part.label,
                disqualifier=under,
                engaged_under=business,
                account_reference=(part.account_reference or "").strip(),
                reason=(part.reason or "").strip(),
            )
        )
    stated = quantise(sum((part.amount for part in found), ZERO))
    whole = quantise(line.deposit_amount or ZERO)
    if stated != whole:
        raise Refused(f"The parts add to SAR {stated:,}; the credit is SAR {whole:,}.")
    return found


async def divide(
    session: AsyncSession,
    case_id: uuid.UUID,
    line: BankLine,
    parts: Sequence[Part],
    *,
    actor: str,
) -> list[BankLinePart]:
    """Records the auditor's division of one credit, replacing any held."""
    found = checked(line, parts)
    await session.execute(delete(BankLinePart).where(BankLinePart.bank_line_id == line.id))
    rows = [
        BankLinePart(
            case_id=case_id,
            bank_line_id=line.id,
            position=position,
            amount=part.amount,
            label=part.label.value,
            disqualifier=part.disqualifier,
            engaged_under=part.engaged_under,
            account_reference=part.account_reference,
            reason=part.reason,
            actor=actor,
        )
        for position, part in enumerate(found, start=1)
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def undivide(session: AsyncSession, case_id: uuid.UUID, line_id: uuid.UUID) -> bool:
    """Puts a credit back under the reading of its wording. True if anything changed."""
    result = await session.execute(
        delete(BankLinePart).where(BankLinePart.case_id == case_id, BankLinePart.bank_line_id == line_id)
    )
    return bool(result.rowcount)


async def held(session: AsyncSession, case_id: uuid.UUID) -> dict[uuid.UUID, list[BankLinePart]]:
    """Every division on the case, by the credit it divides, parts in order."""
    rows = (
        (
            await session.execute(
                select(BankLinePart)
                .where(BankLinePart.case_id == case_id)
                .order_by(BankLinePart.bank_line_id, BankLinePart.position)
            )
        )
        .scalars()
        .all()
    )
    found: dict[uuid.UUID, list[BankLinePart]] = {}
    for row in rows:
        found.setdefault(row.bank_line_id, []).append(row)
    return found


def as_reading(row: BankLinePart, wording: str = "") -> receipts.Reading:
    """One stored part in the shape of a reading, which is how it is placed.

    Confirmed by construction: the parts are the auditor's own answer about the
    line, and nobody else's proposal stands behind them.
    """
    try:
        label = Label(row.label)
    except ValueError:
        label = Label.UNCLEAR
    return receipts.Reading(
        wording=wording,
        key=receipts.fingerprint(wording),
        label=label,
        reason=row.reason,
        account_reference=row.account_reference,
        disqualifier=row.disqualifier,
        engaged_under=row.engaged_under,
        confirmed=True,
    )


def taken(divided: dict[uuid.UUID, list[BankLinePart]]) -> dict[uuid.UUID, tuple[LinePart, ...]]:
    """The divisions in the form a rule reads them."""
    return {
        line_id: tuple(LinePart(amount=quantise(row.amount), reading=as_reading(row)) for row in rows)
        for line_id, rows in divided.items()
    }


__all__ = [
    "MOST_PARTS",
    "Part",
    "Refused",
    "as_reading",
    "checked",
    "credit",
    "divide",
    "held",
    "taken",
    "undivide",
]
