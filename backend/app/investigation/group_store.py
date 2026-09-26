"""Reading and writing what the auditor did to a group, and to one row of it.

:mod:`app.investigation.reading_groups` is the taxonomy and touches no session;
this is the half that knows where the auditor's answers live. Kept apart for the
reason the response clock's arithmetic is kept apart from its queries: the
grouping is worth testing without a database, and the queries are worth
rewriting without anything having to re-derive what a group is.

Two things are stored and one deliberately is not.

**The row overrides are stored**, because an auditor excluding one catering
transaction out of eighteen is a judgement that nothing can recompute. It is
theirs and it has a reason.

**The group decisions are stored**, with the rows they covered frozen on them.

**The groups themselves are not.** A group is what the readings say it is,
recomputed on every read. Storing membership would create a second answer that
drifts from the first, and the first is the one in the letter.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .enums import VERDICTS_OUT, GroupDecision, OverrideAction, ReadingSource, RowVerdict
from .models import ReadingGroupDecision, ReadingRowOverride
from .reading_groups import Override


async def overrides_for(
    session: AsyncSession, case_id: uuid.UUID, question: str
) -> dict[uuid.UUID, Override]:
    """Every row the auditor has taken out of, or moved within, this question.

    Keyed on the row id, which is what :func:`reading_groups.assemble` looks
    them up by. The source table is stored beside it and not in the key: two
    tables cannot produce the same uuid, and carrying the kind into the key
    would make every lookup construct a tuple for a collision that cannot happen.
    """
    rows = (
        (
            await session.execute(
                select(ReadingRowOverride).where(
                    ReadingRowOverride.case_id == case_id,
                    ReadingRowOverride.question == question,
                )
            )
        )
        .scalars()
        .all()
    )
    return {
        row.source_row_id: Override(
            row_id=row.source_row_id,
            # A verdict of anything but "confirmed" takes the row out of the
            # finding as surely as an exclusion does, and for the same reason:
            # the group's decision covers the rows still selected, and a row
            # the auditor cleared, parked on the taxpayer or could not settle
            # is not one a finding is raised over. Which of the three it is
            # lives in the verdict, so the exclusion never has to carry it.
            excluded=row.action is OverrideAction.EXCLUDE
            or (row.verdict is not None and row.verdict in VERDICTS_OUT),
            reason=row.reason,
            to_group=row.to_group,
            verdict=row.verdict.value if row.verdict is not None else "",
        )
        for row in rows
    }


async def override(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    *,
    source_kind: ReadingSource,
    row_id: uuid.UUID,
    action: OverrideAction,
    reason: str,
    to_group: str = "",
    verdict: RowVerdict | None = None,
    actor: str = "",
) -> ReadingRowOverride:
    """Records one row override, replacing any the auditor already made.

    Replaced rather than refused, because the second answer is the auditor's
    current one: somebody who excluded a row and then changed their mind is
    saying the row is back in, and making them delete the first answer to say so
    is a step that teaches nothing.
    """
    held = await session.scalar(
        select(ReadingRowOverride).where(
            ReadingRowOverride.case_id == case_id,
            ReadingRowOverride.question == question,
            ReadingRowOverride.source_row_id == row_id,
        )
    )
    if held is None:
        held = ReadingRowOverride(
            case_id=case_id,
            question=question,
            source_kind=source_kind,
            source_row_id=row_id,
        )
        session.add(held)
    held.action = action
    held.reason = reason
    held.to_group = to_group if action is OverrideAction.MOVE else ""
    # Cleared on anything that is not a decision. An auditor who answered a row
    # and then simply took it out of this decision has withdrawn the answer,
    # and a verdict surviving that would keep reporting a judgement nobody
    # currently holds.
    held.verdict = verdict if action is OverrideAction.DECIDE else None
    held.actor = actor
    await session.flush()
    return held


async def clear_override(session: AsyncSession, case_id: uuid.UUID, question: str, row_id: uuid.UUID) -> bool:
    """Puts a row back where the reading placed it. True if anything changed."""
    result = await session.execute(
        delete(ReadingRowOverride).where(
            ReadingRowOverride.case_id == case_id,
            ReadingRowOverride.question == question,
            ReadingRowOverride.source_row_id == row_id,
        )
    )
    return bool(result.rowcount)


async def decisions_for(
    session: AsyncSession, case_id: uuid.UUID, question: str
) -> dict[str, ReadingGroupDecision]:
    """What has been decided about each group of this question, by group key."""
    rows = (
        (
            await session.execute(
                select(ReadingGroupDecision).where(
                    ReadingGroupDecision.case_id == case_id,
                    ReadingGroupDecision.question == question,
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.group_key: row for row in rows}


async def decide(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    group_key: str,
    *,
    decision: GroupDecision,
    members: Sequence[uuid.UUID],
    note: str = "",
    actor: str = "",
    recommendation_id: uuid.UUID | None = None,
) -> ReadingGroupDecision:
    """Records what the auditor decided about one group, over the rows it covered.

    ``members`` is frozen on the row. A later round re-reads the register and
    the group's membership changes; a decision that silently absorbed the new
    rows would claim the auditor decided about transactions they never saw, and
    a letter drawn from it would name them.

    Amendable, because a decision is. The rows are re-frozen at the moment it is
    changed, which is the only honest answer: an amended decision is a decision
    taken now, over the population as it now stands.
    """
    held = await session.scalar(
        select(ReadingGroupDecision).where(
            ReadingGroupDecision.case_id == case_id,
            ReadingGroupDecision.question == question,
            ReadingGroupDecision.group_key == group_key,
        )
    )
    if held is None:
        held = ReadingGroupDecision(case_id=case_id, question=question, group_key=group_key)
        session.add(held)
    held.decision = decision
    held.note = note
    held.members = [str(row_id) for row_id in members]
    held.actor = actor
    if recommendation_id is not None:
        held.recommendation_id = recommendation_id
    held.updated_at = datetime.now(UTC)
    await session.flush()
    return held


def drifted(held: ReadingGroupDecision, members: Sequence[uuid.UUID]) -> tuple[int, int]:
    """Rows added to, and gone from, the group since the decision was taken.

    What the screen says instead of absorbing them. A group that has grown by
    two since somebody confirmed a finding over seventeen is not a finding over
    nineteen, and the two are not hidden either.
    """
    decided = {str(row_id) for row_id in (held.members or [])}
    now = {str(row_id) for row_id in members}
    return len(now - decided), len(decided - now)


__all__ = [
    "clear_override",
    "decide",
    "decisions_for",
    "drifted",
    "override",
    "overrides_for",
]
