"""Reading the response clock off the database.

:mod:`app.investigation.sla` is the arithmetic and touches no session; this is
the half that knows where the facts live. Kept apart so the rungs, the
boundaries and the fairness rule stay testable as pure functions, and so the
queries below can be rewritten without anything having to re-derive what day 20
means.

Everything here is batched. The caseload asks for the state of every case on a
screen at once, and a per-case round trip turns one list into fifty - the shape
of query that is invisible on a developer's twelve cases and unusable on a real
officer's caseload.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .enums import CorrespondenceStatus, RequestItemStatus
from .models import Correspondence, NonResponseDetermination, RequestItem, TaxpayerRequest
from .sla import Clock, RequestFacts, Thresholds, clock, worst

#: Item statuses that leave something still to arrive.
#:
#: WITHDRAWN counts in neither the outstanding nor the total: an ask the
#: auditor took back is not evidence of the taxpayer's silence, and leaving it
#: in the denominator reports "3 of 7" on a request that now has six items.
OPEN_ITEM_STATUSES: tuple[RequestItemStatus, ...] = (
    RequestItemStatus.OUTSTANDING,
    RequestItemStatus.INSUFFICIENT,
)


async def _item_counts(
    session: AsyncSession, request_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int]]:
    """Outstanding and total per request, counted in the database."""
    if not request_ids:
        return {}
    rows = await session.execute(
        select(RequestItem.request_id, RequestItem.status, func.count(RequestItem.id))
        .where(RequestItem.request_id.in_(request_ids))
        .group_by(RequestItem.request_id, RequestItem.status)
    )
    counts: dict[uuid.UUID, tuple[int, int]] = defaultdict(lambda: (0, 0))
    for request_id, status, total in rows.all():
        if status is RequestItemStatus.WITHDRAWN:
            continue
        outstanding, seen = counts[request_id]
        counts[request_id] = (outstanding + (total if status in OPEN_ITEM_STATUSES else 0), seen + total)
    return dict(counts)


async def _reminders(session: AsyncSession, request_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[int, date]]:
    """Which numbered reminders have actually gone out, and when.

    Read off ``reminder_number`` rather than counted, and restricted to letters
    that were sent: a drafted reminder sitting in the composer has satisfied
    nothing, and treating it as sent would silence the rung that is asking the
    auditor to send it.
    """
    if not request_ids:
        return {}
    rows = await session.execute(
        select(Correspondence.request_id, Correspondence.reminder_number, Correspondence.sent_at)
        .where(
            Correspondence.request_id.in_(request_ids),
            Correspondence.reminder_number.is_not(None),
            Correspondence.status == CorrespondenceStatus.SENT,
            Correspondence.sent_at.is_not(None),
        )
        .order_by(Correspondence.sent_at)
    )
    sent: dict[uuid.UUID, dict[int, date]] = defaultdict(dict)
    for request_id, number, sent_at in rows.all():
        # First one wins: a reminder re-sent after a bounce does not restart
        # the rung it already satisfied.
        sent[request_id].setdefault(number, sent_at.date())
    return dict(sent)


async def _determined(session: AsyncSession, request_ids: list[uuid.UUID]) -> dict[uuid.UUID, object]:
    if not request_ids:
        return {}
    rows = await session.execute(
        select(NonResponseDetermination.request_id, NonResponseDetermination.decided_at).where(
            NonResponseDetermination.request_id.in_(request_ids)
        )
    )
    return dict(rows.all())


async def for_cases(
    session: AsyncSession,
    case_ids: list[uuid.UUID],
    *,
    today: date | None = None,
    thresholds: Thresholds | None = None,
) -> dict[uuid.UUID, list[Clock]]:
    """Every request's clock, per case, oldest request first.

    A case with no requests is absent from the result rather than present with
    an empty list, so a caller cannot accidentally read "no clocks" as a state.
    """
    if not case_ids:
        return {}
    thresholds = thresholds or Thresholds.configured()

    requests = (
        (
            await session.execute(
                select(TaxpayerRequest)
                .where(TaxpayerRequest.case_id.in_(case_ids))
                .order_by(TaxpayerRequest.created_at)
            )
        )
        .scalars()
        .all()
    )
    if not requests:
        return {}

    ids = [request.id for request in requests]
    counts = await _item_counts(session, ids)
    reminders = await _reminders(session, ids)
    determined = await _determined(session, ids)

    by_case: dict[uuid.UUID, list[Clock]] = defaultdict(list)
    for request in requests:
        outstanding, total = counts.get(request.id, (0, 0))
        facts = RequestFacts(
            request_id=request.id,
            request_number=request.request_number,
            status=request.status,
            sent_at=request.sent_at,
            due_at=request.due_at,
            closed_at=request.closed_at,
            outstanding=outstanding,
            total=total,
            reminders=tuple(sorted(reminders.get(request.id, {}).items())),
            extension_until=request.extension_until,
            extension_reason=request.extension_reason,
            snoozed_until=request.snoozed_until,
            snooze_reason=request.snooze_reason,
            determined_at=determined.get(request.id),
        )
        by_case[request.case_id].append(clock(facts, today=today, thresholds=thresholds))
    return dict(by_case)


async def for_case(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    today: date | None = None,
    thresholds: Thresholds | None = None,
) -> list[Clock]:
    """Every request's clock on one case."""
    found = await for_cases(session, [case_id], today=today, thresholds=thresholds)
    return found.get(case_id, [])


async def headline(
    session: AsyncSession,
    case_ids: list[uuid.UUID],
    *,
    today: date | None = None,
    thresholds: Thresholds | None = None,
) -> dict[uuid.UUID, Clock]:
    """The one clock a caseload row shows, per case.

    Cases with no request are absent: a row with no clock shows nothing, which
    is different from - and must never render as - a row that is on time.
    """
    everything = await for_cases(session, case_ids, today=today, thresholds=thresholds)
    return {case_id: found for case_id, clocks in everything.items() if (found := worst(clocks))}


__all__ = ["OPEN_ITEM_STATUSES", "for_case", "for_cases", "headline"]
