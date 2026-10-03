"""What is still waiting on the auditor, counted rather than enforced.

A round used to be worth running only after the confirm work was done. Not
because anything refused it - the route lets it through - but because the
checks inside decline: a reconciliation reading accounts nobody has classified
reports ``NOT_RUN`` and names what stopped it, and a rule put to readings
nobody agreed sees an empty set. An auditor who ran a round before settling
anything got a screen of declines, which is accurate and worth nothing.

So the confirm gates stop being the thing that decides whether to run, and
become the thing an auditor is told about first. This counts what is
outstanding, by queue, with what settling it would unlock - and the round runs
either way.

**Two kinds of outstanding, and only one of them stops anything.**

    a worksheet nobody has named    parsed into nothing, so there is no
                                    population for a check to run over or to
                                    decline about. The round refuses, as it
                                    always has
    everything else                 a reading. There is an answer to proceed
                                    on, or there will be once the round's
                                    reading phase runs; what is missing is
                                    somebody standing behind it

The second is what the warning is for. Settling it first is better and takes a
few minutes; running without it is a decision an auditor is allowed to make,
and the round records that they made it.

**Counted from the same place the tabs count from.** Every number here comes
from :func:`readings.outstanding_for`, deduplicated by question *and*
population the way :func:`readings.outstanding` does - neither is an identity
on its own, since rule 15 asks one question of the purchase register and of the
chart of accounts, and rules 24 and 26 ask it of two import regimes. A queue
counted by key alone is counted twice or once depending on which rule reached
it first, and a second way of counting one queue is how two screens come to
disagree about how much work is left.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import PackSheet

__all__ = [
    "Kind",
    "Outstanding",
    "Pending",
    "Where",
    "what_is_pending",
]


class Kind(StrEnum):
    """What sort of confirmation is outstanding."""

    #: A worksheet nobody has said what it is. The one that still refuses.
    DOCUMENT_KIND = "DOCUMENT_KIND"
    #: A reading question's rows, unread or read and not agreed.
    READING = "READING"


class Where(StrEnum):
    """The screen a queue is settled on.

    Carried as a value rather than only as the sentence underneath, because a
    screen that names a place without being able to go there is a screen giving
    directions. An auditor told "Documents, under Readings" has been told where
    it is and still has to find it, and the queue most worth settling is the one
    they are least likely to have seen - which is the whole reason this dialog
    exists.
    """

    #: The pack itself, where a worksheet is said to be something.
    RECEIVED_DOCUMENTS = "RECEIVED_DOCUMENTS"
    #: What the file's own words mean, settled before anything is concluded.
    READINGS = "READINGS"


#: What each place is called on screen.
#:
#: One table, so the sentence an auditor reads and the button that takes them
#: there cannot name two different screens - which is how a reorganisation of
#: the tabs leaves correct-sounding directions to a section that moved.
_WHERE_IS: dict[Where, str] = {
    Where.RECEIVED_DOCUMENTS: "Documents, under Received documents",
    Where.READINGS: "Documents, under Readings",
}


@dataclass(frozen=True, slots=True)
class Outstanding:
    """One queue of decisions, and what it is holding up."""

    kind: Kind
    #: What the queue is, as the tab that owns it names it.
    label: str
    #: How many decisions are waiting.
    waiting: int
    #: What settling this would let run, in the words of the check it feeds.
    unlocks: str = ""
    #: Where the auditor goes to settle it.
    settle_at: Where = Where.READINGS

    @property
    def settled_on(self) -> str:
        """That place, in the words the tab bar uses for it."""
        return _WHERE_IS[self.settle_at]

    @property
    def blocks_the_round(self) -> bool:
        """Whether the round refuses while this is outstanding."""
        return self.kind is Kind.DOCUMENT_KIND


@dataclass(frozen=True, slots=True)
class Pending:
    """Everything outstanding on one case, worst first."""

    items: tuple[Outstanding, ...] = ()

    @property
    def waiting(self) -> int:
        return sum(item.waiting for item in self.items)

    @property
    def blocking(self) -> tuple[Outstanding, ...]:
        """What refuses the round. A worksheet nobody has named, and nothing else."""
        return tuple(item for item in self.items if item.blocks_the_round)

    @property
    def settleable(self) -> tuple[Outstanding, ...]:
        """What an auditor may settle, or may knowingly run without."""
        return tuple(item for item in self.items if not item.blocks_the_round)

    @property
    def settled(self) -> bool:
        return not self.items

    @property
    def may_run(self) -> bool:
        """Whether a round can be run at all, settled or not."""
        return not self.blocking


async def _document_kinds(session: AsyncSession, case_id: uuid.UUID) -> Outstanding | None:
    """Worksheets nobody has said what they are.

    The one queue that still refuses the round, and not out of stubbornness: an
    unnamed sheet is parsed into nothing, so there is no population for a check
    to run over and nothing for it to decline about either. A round that
    skipped them would report a clean analysis of part of the pack, and the
    part it left out is invisible in every number it produces.
    """
    rows = (
        (
            await session.execute(
                select(PackSheet.sheet_name)
                .where(PackSheet.case_id == case_id, PackSheet.confirmed_at.is_(None))
                .order_by(PackSheet.position)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return None
    named = ", ".join(f"'{name}'" for name in rows[:5])
    more = f" and {len(rows) - 5} more" if len(rows) > 5 else ""
    return Outstanding(
        kind=Kind.DOCUMENT_KIND,
        label=f"Worksheets waiting to be identified: {named}{more}",
        waiting=len(rows),
        unlocks="Everything. A sheet nobody has named is parsed into nothing, so no check reaches it.",
        settle_at=Where.RECEIVED_DOCUMENTS,
    )


async def _readings(session: AsyncSession, case_id: uuid.UUID) -> list[Outstanding]:
    """Each reading queue, counted and named the way its own card names it."""
    from . import readings

    seen: set[tuple[str, str]] = set()
    found: list[Outstanding] = []
    for card in (*readings.rules(), readings.classification()):
        for question in card.questions:
            key = (question.key, question.population.key if question.population else "")
            if key in seen:
                continue
            seen.add(key)
            waiting = await readings.outstanding_for(session, case_id, question)
            if not waiting:
                continue
            found.append(
                Outstanding(
                    kind=Kind.READING,
                    label=f"{card.title} - {question.asking.lower()}",
                    waiting=waiting,
                    unlocks=question.feeds,
                    settle_at=Where.READINGS,
                )
            )
    return found


async def what_is_pending(session: AsyncSession, case_id: uuid.UUID) -> Pending:
    """Every confirmation this case is waiting on, worst first.

    Worst first means the one that refuses the round leads, then the queues by
    how much is in them. An auditor reading this is deciding whether to spend
    the time settling or to run now and settle from the findings, and the one
    that takes the decision away from them belongs at the top of the list.
    """
    items: list[Outstanding] = []
    blocking = await _document_kinds(session, case_id)
    if blocking is not None:
        items.append(blocking)
    items.extend(await _readings(session, case_id))

    items.sort(key=lambda item: (0 if item.blocks_the_round else 1, -item.waiting, item.label))
    return Pending(items=tuple(items))
