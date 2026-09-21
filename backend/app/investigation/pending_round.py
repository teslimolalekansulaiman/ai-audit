"""What a round run now would report that the stored round did not.

An auditor settles sixty-seven purchase descriptions, presses the last button
and is shown exactly the screen they were shown an hour earlier. Nothing says
the work was recorded, nothing says a round has to run before any check takes
it up, and the button that runs one is three screens away under Received
documents. The conclusion they draw is that the platform threw the work away -
and the next auditor does not do the work at all.

The reconciliation screen already solved this for its own figures: a
confirmed reading does not reach a finding until a round runs, so each
comparison carries what it *would* conclude, labelled as provisional
everywhere it appears. This is the same answer for the checks, and for the
screens that hold the decisions rather than the comparisons.

Three things keep it honest, and they are the same three that govern the
reconciliation preview.

**It claims what it can actually establish.** Not "your readings are worth SAR
n" - the preview cannot attribute a difference to one cause, and a document
re-uploaded since the round moves figures too. What it says is what it knows:
a round run now would report these checks differently. The count of readings
agreed since the round sits beside that as the reason the auditor came looking,
not as a claim about which rows moved.

**Nothing here is a finding, and nothing is stored.** The round remains the
only thing that produces either. A figure that looks like a result and was
never recorded against a round is worse than no figure: an auditor cannot cite
it and nobody can reproduce it. So the wording is provisional wherever it is
shown, and this module writes nothing.

**A preview that could not run says so.** :attr:`Pending.previewed` is the
difference between "a round would change nothing" and "we did not look", which
are the same screen and opposite facts - rule 2, applied to a preview rather
than to a check.

It is computed through :func:`app.rules.registry.execute`, the same path the
round itself takes, so the preview and the round it predicts cannot disagree
about how a rule is run. And it is computed only where there is something to
preview: a case with nothing agreed since its round pays one count query.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AuditCase
from .enums import RuleStatus
from .models import ReceiptReading, RuleResult

__all__ = ["Change", "Pending", "agreed_since", "preview"]

#: The most checks a banner names. Past this the list stops being something an
#: auditor reads and becomes something they scroll, and the count carries the
#: rest. Ordered by what moved most, so the ones named are the ones worth
#: naming.
SHOWN = 6


@dataclass(frozen=True, slots=True)
class Change:
    """One check a round run now would report differently.

    Both sides are carried. A screen showing only what it would become makes
    the reader find the current figure elsewhere on the page and compare by
    eye, which is how a provisional number gets mistaken for a recorded one.
    """

    rule_code: str
    rule_name: str
    was_status: RuleStatus
    was_records: int = 0
    was_vat_impact: Decimal | None = None
    status: RuleStatus = RuleStatus.NOT_RUN
    records: int = 0
    vat_impact: Decimal | None = None

    @property
    def moved(self) -> Decimal:
        """How much the tax figure moves, as a magnitude, for ordering."""
        was = abs(self.was_vat_impact or Decimal("0"))
        now = abs(self.vat_impact or Decimal("0"))
        return abs(now - was)


@dataclass(frozen=True, slots=True)
class Pending:
    """Readings agreed since the round, and what taking them up would do."""

    #: Readings the auditor has agreed that this round did not take up. The
    #: reason the screen has something to say at all.
    readings_since: int = 0
    #: Whether the preview ran. False where no round is stored to compare
    #: against, or where the live run could not be built - in which case the
    #: screen says a round is needed and claims nothing about what it would
    #: find.
    previewed: bool = False
    #: Checks that would conclude differently, most movement first. Empty with
    #: ``previewed`` true is a real answer: the readings are recorded and no
    #: check moves on them, which an auditor should be told rather than left to
    #: infer from a banner that says nothing.
    changes: tuple[Change, ...] = field(default_factory=tuple)

    @property
    def waiting(self) -> bool:
        """Whether anything is owed to a round at all."""
        return self.readings_since > 0


async def agreed_since(session: AsyncSession, case_id: uuid.UUID, round_) -> int:
    """Readings the auditor has agreed that this round did not take up.

    Agreed, not merely proposed: the confirm gate is what makes a reading count
    anywhere else and it counts here for the same reason. A proposal nobody has
    looked at is not work the screen should claim a round has yet to take up.

    Readings are stored against the taxpayer rather than the case, because a
    wording settled on one case is settled for the next. So is this count, and
    deliberately: a reading agreed while working another case of the same
    taxpayer is a reading this case's round has not taken up either.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return 0
    started = getattr(round_, "started_at", None) or getattr(round_, "created_at", None)
    if started is None:
        return 0
    return int(
        await session.scalar(
            select(func.count())
            .select_from(ReceiptReading)
            .where(
                ReceiptReading.taxpayer_id == case.taxpayer_id,
                ReceiptReading.confirmed.is_(True),
                ReceiptReading.confirmed_at > started,
            )
        )
        or 0
    )


async def preview(session: AsyncSession, case_id: uuid.UUID, round_) -> Pending:
    """What a round run now would report differently, and why one is owed.

    Returns without running anything where nothing has been agreed since the
    round. That is the common case and it costs one count query; the live pass
    is paid for only when an auditor has actually done work that no check has
    taken up, which is exactly when it is worth paying for.
    """
    waiting = await agreed_since(session, case_id, round_)
    if not waiting or round_ is None:
        return Pending(readings_since=waiting)

    stored = {
        result.rule_code: result
        for result in (await session.execute(select(RuleResult).where(RuleResult.round_id == round_.id)))
        .scalars()
        .all()
    }
    if not stored:
        # A round with no results recorded has nothing to be compared against,
        # and a preview against nothing would report every check as a change.
        return Pending(readings_since=waiting)

    try:
        found = _live(await _context(session, case_id))
    except Exception:  # pragma: no cover - a preview must never break a screen
        # The stored round is the record and it is already on the page. A
        # preview that fails is a preview nobody sees, not a screen that fails,
        # and `previewed` stays false so nothing reads its silence as "nothing
        # would change".
        return Pending(readings_since=waiting)

    changes = [
        change
        for code, executed in found.items()
        if (record := stored.get(code)) is not None
        and (change := _compare(code, executed, record)) is not None
    ]
    changes.sort(key=lambda change: (-change.moved, change.rule_code))
    return Pending(readings_since=waiting, previewed=True, changes=tuple(changes))


async def _context(session: AsyncSession, case_id: uuid.UUID):
    """The case as it stands now, read the way a round would read it."""
    from .orchestrator import build_rule_context

    return await build_rule_context(session, case_id)


def _live(ctx) -> dict[str, object]:
    """Every rule run against the current context, by rule code.

    Through the registry's own executor rather than a copy of it, so a preview
    and the round it predicts cannot disagree about how a rule is run - including
    what a limitation of the file withholds from it.
    """
    from ..rules.profile import profile
    from ..rules.registry import execute

    return {item.rule.spec.code: item for item in execute(ctx, limitations=profile(ctx))}


def _compare(code: str, executed, record: RuleResult) -> Change | None:
    """One check's live answer against what the round recorded, or nothing.

    Two verdicts that agree are not a change, and a screen that listed them
    would bury the handful that moved under sixty that did not.

    A rule the live pass could not run is never reported as a change. It has
    not established that a round would withdraw the finding - only that this
    context cannot speak to it, which is a different thing and the one an
    auditor must not read as "agreeing your readings un-ran a check".
    """
    outcome = executed.outcome
    if outcome.status is RuleStatus.NOT_RUN and record.status is not RuleStatus.NOT_RUN:
        return None

    records = int(getattr(outcome, "records_affected", 0) or 0)
    tax = getattr(outcome, "vat_impact", None)
    was_records = int(record.records_affected or 0)
    was_tax = record.vat_impact
    if outcome.status is record.status and records == was_records and tax == was_tax:
        return None

    return Change(
        rule_code=code,
        rule_name=executed.rule.spec.name,
        was_status=record.status,
        was_records=was_records,
        was_vat_impact=was_tax,
        status=outcome.status,
        records=records,
        vat_impact=tax,
    )
