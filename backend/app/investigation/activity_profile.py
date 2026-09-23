"""What a taxpayer appears to sell, and what it appears to buy.

Rule 16 asks whether the nature of a taxpayer's purchases is consistent with the
nature of its supplies. The reading half of that - which individual lines an
auditor would have to ask about - has existed for a while and stays. What it
never produced is the thing an auditor actually wants first: a picture of the
business. Twelve lines flagged out of four hundred says nothing about whether
the four hundred look like a retailer, a contractor or a holding company.

So each register is grouped by what its descriptions say, and the two profiles
are shown side by side. It is deliberately **not a comparison**. A consulting
firm buys laptops and sells advice; a manufacturer buys steel and sells
machines; a retailer buys packaging nobody is ever invoiced for. Purchase
description not matching sales description was never a finding and is not one
here - the profiles are read by a person, who can see in a moment whether the
shape is what the trade would produce.

Three properties, each the rule the module is written to:

**The model names the groups; Python does every number.** The classifier places
each distinct wording into a group it names, and never sees an amount. Shares
are summed from the rows afterwards. A percentage a model estimated would be a
figure nobody could check, beside one anybody can.

**The vocabulary is the register's, not ours.** There is no list of activity
categories. A fixed one would be a list of the trades somebody thought of in
advance, and the business that is not on it would come back unclassified in
every line - which is rule 1's failure mode with the vocabulary on the other
side of the question.

**What it could not place is a slice with a name.** Descriptions nobody could
group, and rows carrying no description at all, are counted and shown. A profile
that silently dropped them would report the shape of the half of the register it
happened to understand.

And nothing here concludes. The rule's own action is to raise an observation;
the auditor asks the taxpayer or does not.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.investigator import StandInError
from ..domain.money import ZERO, quantise
from ..llm.service import LLMService
from ..models import AuditCase
from . import populations, receipts
from .models import ActivityProfileEntry
from .populations import Population


class Side(StrEnum):
    """Which register a profile is of."""

    SALES = "SALES"
    PURCHASES = "PURCHASES"


_POPULATION: dict[Side, Population] = {
    Side.SALES: populations.SALES,
    Side.PURCHASES: populations.PURCHASES,
}

_ASKED: dict[Side, str] = {
    Side.SALES: "what the taxpayer sold",
    Side.PURCHASES: "what the taxpayer bought",
}

#: What a slice is called where nothing could place its lines.
#:
#: Named rather than omitted, and named differently from the rows that describe
#: nothing: one is a limit of the reading and the other a limit of the file, and
#: an auditor can do something about the second.
UNPLACED = "Could not be placed"
UNDESCRIBED = "No description on the line"

#: And a third, for wordings nothing has read at all.
#:
#: Split out after a screen showed a register nobody had grouped as 100% "could
#: not be placed", which reads as a file nothing could make sense of rather than
#: as work nobody has done yet. The two are the distinction the readings already
#: draw between unread and unclear, and it is the same reason: a limit of the
#: reading and a limit of the description need different things from an auditor,
#: and only one of them is a button away.
UNGROUPED = "Not yet grouped"


@dataclass(frozen=True, slots=True)
class Slice:
    """One group of a register, and what it comes to."""

    label: str
    wordings: int
    lines: int
    amount: Decimal = ZERO
    tax: Decimal = ZERO
    #: Share of the register's value, to one decimal place. Python's.
    share: float = 0.0
    #: Whether this is a group the reading named, or one of the two residues.
    placed: bool = True


@dataclass(slots=True)
class Profile:
    """One register, grouped."""

    side: Side
    slices: list[Slice] = field(default_factory=list)
    lines: int = 0
    wordings: int = 0
    amount: Decimal = ZERO
    #: Why there is nothing to show, where there is nothing.
    reason: str = ""

    @property
    def available(self) -> bool:
        return bool(self.slices)


async def read(session: AsyncSession, llm: LLMService, case_id: uuid.UUID, side: Side) -> dict:
    """Groups whatever wordings this register carries and nobody has grouped.

    Once per wording, once per case, and never re-grouped: the discipline the
    readings already have, for the same reasons. Per case rather than per
    taxpayer, because a profile is a statement about a period - what a business
    sold last year is not what it sells now, and carrying the grouping forward
    would report the old shape over the new register.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await populations.rows_of(session, case_id, _POPULATION[side])
    if not rows:
        return {"ran": False, "reason": _POPULATION[side].absent, "read": 0}

    wordings = receipts.distinct(rows)
    held = await _held(session, case_id, side)
    outstanding = [w for w in wordings if w.key not in held]
    if not outstanding:
        return {
            "ran": True,
            "read": 0,
            "wordings": len(wordings),
            "reason": "Every description in this register is already grouped.",
        }

    try:
        placed = await _ask(llm, case, side, outstanding)
    except StandInError as error:
        return {
            "ran": False,
            "read": 0,
            "wordings": len(wordings),
            "reason": (
                f"No model is connected, so {_ASKED[side]} cannot be summarised."
                if error.stand_in
                else f"A model answered, but what came back could not be read. {error}"
            ),
        }

    from ..ai import prompts

    written = 0
    for wording in outstanding:
        answer = placed.get(wording.key)
        if answer is None:
            # Nothing came back for it. Left unstored so a later run asks again,
            # rather than written out as unplaceable - which would claim the
            # description was read and found wanting.
            continue
        group, reason = answer
        session.add(
            ActivityProfileEntry(
                case_id=case_id,
                side=side.value,
                fingerprint=wording.key,
                wording=wording.text,
                group_label=group,
                reason=reason,
                prompt_version=prompts.ACTIVITY_PROFILE.version,
            )
        )
        written += 1
    await session.flush()
    return {
        "ran": True,
        "read": written,
        "wordings": len(wordings),
        "outstanding": len(outstanding),
        "reason": f"{written} of {len(outstanding)} description(s) were grouped.",
    }


async def _ask(llm: LLMService, case: AuditCase, side: Side, wordings) -> dict[str, tuple[str, str]]:
    """The classifier, asked to name groups rather than to answer a question."""
    from ..ai import prompts
    from ..ai.sweep import _complete
    from ..llm.config import ModelRole

    payload = await _complete(
        llm,
        prompts.ACTIVITY_PROFILE,
        case_ref=str(case.case_number),
        agent="activity-profile",
        fields={
            "side": _ASKED[side],
            "activities": ", ".join(
                item.activity_code for item in sorted(case.taxpayer.activities, key=lambda a: a.position)
            )
            if getattr(case, "taxpayer", None) is not None
            else "not recorded on this case",
            "lines": "\n".join(f"{w.key} | {w.text}" for w in wordings),
        },
        role=ModelRole.CLASSIFICATION,
    )
    found: dict[str, tuple[str, str]] = {}
    keys = {w.key for w in wordings}
    for entry in payload.get("lines", []):
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("ref", "")).strip()
        if ref not in keys or ref in found:
            continue
        found[ref] = (
            str(entry.get("group", "")).strip(),
            str(entry.get("reason", "")).strip(),
        )
    return found


async def _held(session: AsyncSession, case_id: uuid.UUID, side: Side) -> dict[str, ActivityProfileEntry]:
    rows = (
        (
            await session.execute(
                select(ActivityProfileEntry).where(
                    ActivityProfileEntry.case_id == case_id,
                    ActivityProfileEntry.side == side.value,
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.fingerprint: row for row in rows}


async def profile(session: AsyncSession, case_id: uuid.UUID, side: Side) -> Profile:
    """One register's shape, with every share computed from its own rows."""
    population = _POPULATION[side]
    rows = await populations.rows_of(session, case_id, population)
    found = Profile(side=side)
    if not rows:
        found.reason = population.absent
        return found

    held = await _held(session, case_id, side)
    wordings = receipts.distinct(rows)
    found.lines = len(rows)
    found.wordings = len(wordings)

    buckets: dict[str, list] = {}
    described = 0
    for wording in wordings:
        described += len(wording.rows)
        entry = held.get(wording.key)
        if entry is None:
            label = UNGROUPED
        else:
            label = (entry.group_label or "").strip() or UNPLACED
        buckets.setdefault(label, []).append(wording)

    undescribed = found.lines - described
    total = quantise(sum((population.money(w.rows).amount for w in wordings), ZERO))
    if undescribed:
        # Counted apart from the unplaced, and valued at nothing rather than
        # guessed: a row with no description is a limit of the file and its
        # money is still in the register's total.
        blank = [row for row in rows if not (getattr(row, "description", "") or "").strip()]
        total += population.money(blank).amount

    slices: list[Slice] = []
    for label, group in buckets.items():
        flat = [row for wording in group for row in wording.rows]
        money = population.money(flat)
        slices.append(
            Slice(
                label=label,
                wordings=len(group),
                lines=len(flat),
                amount=quantise(money.amount),
                tax=quantise(money.tax),
                share=_share(money.amount, total),
                placed=label not in (UNPLACED, UNGROUPED),
            )
        )
    if undescribed:
        blank = [row for row in rows if not (getattr(row, "description", "") or "").strip()]
        money = population.money(blank)
        slices.append(
            Slice(
                label=UNDESCRIBED,
                wordings=0,
                lines=undescribed,
                amount=quantise(money.amount),
                tax=quantise(money.tax),
                share=_share(money.amount, total),
                placed=False,
            )
        )

    # Largest first, with the residues last however large they are: they are
    # what the profile could not say, and a screen that led with them would read
    # as a failure rather than as a limit stated.
    slices.sort(key=lambda s: (s.placed is False, -abs(s.amount)))
    found.slices = slices
    found.amount = total
    return found


def _share(amount: Decimal, total: Decimal) -> float:
    """One slice's share of the register, to a tenth of a per cent.

    Python's, from the rows. The model is never shown an amount and is never
    asked for a share - a percentage it estimated would be a figure nobody could
    check, printed beside one anybody can.
    """
    if not total:
        return 0.0
    return round(float(abs(amount) / abs(total)) * 100, 1)


async def both(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """The two profiles and what they leave to the auditor.

    Assembled in Python, including the sentence under them. A model-written
    summary of two figures it did not compute would be prose about arithmetic it
    never saw.
    """
    sales = await profile(session, case_id, Side.SALES)
    purchases = await profile(session, case_id, Side.PURCHASES)
    return {
        "sales": sales,
        "purchases": purchases,
        "note": (
            "Indicative semantic analysis, and not a comparison. What a business buys is not "
            "what it sells - a consultancy buys laptops, a manufacturer buys steel, a retailer "
            "buys packaging nobody is invoiced for - so a purchase whose description does not "
            "appear in the sales profile is not a finding. The lines worth asking about are the "
            "ones the reading below marks, and the rule's own action is to raise an observation."
        ),
    }


__all__ = [
    "UNDESCRIBED",
    "UNGROUPED",
    "UNPLACED",
    "Profile",
    "Side",
    "Slice",
    "both",
    "profile",
    "read",
]
