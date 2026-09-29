"""The notice about a taxpayer, assembled here and published somewhere else.

At the end of the escalation ladder, where five letters have gone out and a
decision has been recorded on the silence, the department publishes a notice
about the taxpayer. This module assembles what that notice can rest on, decides
whether it may be composed at all, and hands the result to the correspondence
table like any other letter.

Three things it is careful about.

**It assembles; it does not accuse.** Everything here is a fact with a date
somebody can check: what was asked for, when the request went out, what is
still outstanding, which rungs were sent and on what day, and that a decision on
the absence of a response was recorded. What the taxpayer is *said to have
failed to do* is not derived from any of that. It is a judgement about a named
company with consequences in public, and it is the auditor's, typed by them,
required before anything is composed, and reproduced without a word changed.

**The gate is a recorded human decision, not a day count.** A notice may be
composed once at least one request on the case carries a
:class:`NonResponseDetermination`. The clock reaching its decision rung already
means the ladder was climbed - ``sla`` refuses to reach that rung until every
rung above it has gone out - but climbing the ladder is not the same as somebody
having taken a position on the silence. A published allegation ahead of the
decision that justifies it is a notice ahead of its own basis.

**What it will not refuse.** Not the treatment the auditor chose: concluding
with no adjustment is a position about the tax, and a taxpayer can owe nothing
and still have obstructed the audit. Not the penalty position: publication and
penalty are different consequences and the platform holds no theory connecting
them. Not a second request still properly inside its standard: an additional ask
raised last month does not un-silence a taxpayer who ignored the opening one for
five letters. Each of those is shown and none of them votes - declining because
a screen could not be sure is the safe-looking failure CLAUDE.md rule 2 names.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import clocks, determination
from . import correspondence as corr
from .enums import CorrespondenceStatus, CorrespondenceType
from .models import Correspondence
from .sla import Ladder

#: What the auditor is told when the ladder has not produced a basis yet. It
#: names the next step rather than the failed condition: "no determination
#: exists" is a fact about a table, and the auditor needs to know which screen
#: to open.
NO_BASIS = (
    "A notice rests on a recorded decision about the silence, and none is on this case yet. "
    "Open the decision on a request that has run out of reminders and record what you "
    "decided; the notice can be composed afterwards."
)


@dataclass(frozen=True, slots=True)
class RequestRecord:
    """One request, and what went out chasing it."""

    request_number: str
    sent_on: date | None
    items_asked: int
    items_outstanding: int
    #: The rung's name and the day it was sent. Named rather than counted:
    #: "five reminders" and "two reminders, an escalation, and two letters to
    #: officers of the company" are the same number and not the same record.
    letters: list[tuple[str, date]] = field(default_factory=list)
    #: Whether a decision on this request's silence has been recorded.
    decided: bool = False


@dataclass(frozen=True, slots=True)
class BasisRecord:
    """That a decision was recorded on one request, and when."""

    request_number: str
    decided_on: date | None
    decided_by: str = ""


@dataclass(frozen=True, slots=True)
class Prospect:
    """What a notice on this case could rest on, and whether it may be composed."""

    available: bool
    #: Why not, where it may not. Empty where it may.
    reason: str
    requests: tuple[RequestRecord, ...] = ()
    basis: tuple[BasisRecord, ...] = ()
    #: Requests with no decision recorded against them. Shown, never a veto:
    #: a live ask alongside a dead one is ordinary, and refusing on it would be
    #: the platform inventing a theory of publication.
    undecided: tuple[str, ...] = ()
    #: Notices already on this case, by status, so a second one is a choice
    #: rather than an accident.
    already_drafted: int = 0
    already_published: int = 0


def _rung_names() -> dict[int, str]:
    """The configured ladder's rung labels, by number.

    Read from the ladder rather than written here, so a department that
    reconfigures its standard gets a notice naming the letters it actually
    sends. A rung the ladder no longer defines still has a number on the record
    and is named by it, because a letter that went out is a fact and a
    reconfiguration does not unsend it.
    """
    return {rung.number: rung.label for rung in Ladder.configured().rungs}


async def prospect(session: AsyncSession, case_id: uuid.UUID, *, today: date | None = None) -> Prospect:
    """The record a notice would rest on, whether or not one may be composed.

    Returned in both cases on purpose. An auditor told only "not yet" learns
    nothing about how far the case has actually got, and the list of what has
    gone out is the thing that tells them which request to take a decision on.
    """
    found = await clocks.for_case(session, case_id, today=today)
    decisions = await determination.for_case(session, case_id)
    decided_by_request = {row.request_id: row for row in decisions}
    names = _rung_names()

    requests: list[RequestRecord] = []
    for clock in found:
        letters = [(names.get(number, f"Reminder {number}"), sent) for number, sent in clock.reminders_on]
        requests.append(
            RequestRecord(
                request_number=clock.request_number,
                sent_on=clock.sent_on,
                items_asked=clock.total,
                items_outstanding=clock.outstanding,
                letters=letters,
                decided=clock.request_id in decided_by_request,
            )
        )

    numbers = {clock.request_id: clock.request_number for clock in found}
    basis = tuple(
        BasisRecord(
            request_number=numbers.get(row.request_id, ""),
            decided_on=row.decided_at.date() if row.decided_at else None,
            decided_by=row.decided_by,
        )
        for row in decisions
    )

    existing = (
        (
            await session.execute(
                select(Correspondence.status).where(
                    Correspondence.case_id == case_id,
                    Correspondence.kind == CorrespondenceType.PUBLIC_NOTICE,
                    Correspondence.status != CorrespondenceStatus.SUPERSEDED,
                )
            )
        )
        .scalars()
        .all()
    )

    return Prospect(
        available=bool(decisions),
        reason="" if decisions else NO_BASIS,
        requests=tuple(requests),
        basis=basis,
        undecided=tuple(item.request_number for item in requests if not item.decided),
        already_drafted=sum(1 for status in existing if status is not CorrespondenceStatus.SENT),
        already_published=sum(1 for status in existing if status is CorrespondenceStatus.SENT),
    )


async def draft(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    allegation: str,
    today: date | None = None,
) -> tuple[Correspondence | None, str]:
    """Composes the notice, or refuses and says why.

    Two refusals, and both are about the notice having something to stand on.
    Without a recorded decision there is no basis; without the auditor's own
    statement there is nothing to publish, because the platform does not write
    that sentence and will not compose a document around a blank where it goes.
    """
    found = await prospect(session, case_id, today=today)
    if not found.available:
        return None, found.reason
    if not allegation.strip():
        return None, (
            "A notice states what the taxpayer is said to have failed to do, in your words. "
            "The platform assembles the record and does not write that sentence."
        )

    # Imported here rather than at module scope: ``service`` imports most of
    # this package, and a top-level import would close the cycle.
    from . import service

    # The taxpayer's name lives on the taxpayer, not the case, and the header
    # builder is the one place that knows it. Rebuilding it here would put the
    # company's name on a published document by a second route.
    header = await service._case_header(session, case_id)
    if header is None:
        return None, "That case could not be found."

    draft_letter = corr.compose_public_notice(
        header,
        allegation=allegation,
        requests=[
            corr.NoticeRequest(
                request_number=item.request_number,
                sent_on=item.sent_on,
                items_asked=item.items_asked,
                items_outstanding=item.items_outstanding,
                letters=list(item.letters),
            )
            for item in found.requests
        ],
        basis=[
            corr.NoticeBasis(
                request_number=item.request_number,
                decided_on=item.decided_on,
                decided_by=item.decided_by,
            )
            for item in found.basis
        ],
    )

    record = await service._store_draft(
        session,
        case_id=case_id,
        kind=CorrespondenceType.PUBLIC_NOTICE,
        draft=draft_letter,
        round_number=None,
        # A notice supersedes an earlier unpublished notice on the same case and
        # nothing else. It attaches to no request - it is about the case - so
        # the filter is the kind, and a published one is already out of reach
        # because ``_store_draft`` never supersedes a sent letter.
        supersede_filter=Correspondence.kind == CorrespondenceType.PUBLIC_NOTICE,
    )
    return record, ""


__all__ = ["NO_BASIS", "BasisRecord", "Prospect", "RequestRecord", "draft", "prospect"]
