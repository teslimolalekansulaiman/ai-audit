"""The response clock: how long the taxpayer has had, and what that asks of us.

Derived, never stored. A stored state is correct only between the moment a job
last ran and the moment it should next have run; every reading in between is a
stale answer that looks like a fresh one. Computed from the request's own sent
date and today's date, it is right every time anybody looks, and the flags need
no scheduler at all.

The clock hangs on a :class:`~app.investigation.models.TaxpayerRequest`, not on
the case. A case carries the opening request and every additional one the
investigation turned out to need, each with its own sent date, its own reminder
history and its own decision. The caseload column shows the worst of them; the
case itself shows them all. A single case-level clock could not have said that.

Three things this module refuses to do, each for the same reason - a workflow
state that overstates what is known is the same defect as a rule that reports a
pass without looking:

* **A request nobody sent has no state.** Not "on time": there is nothing to be
  on time for, and a green badge on a case where no letter ever went out is a
  pass on a question nobody asked.
* **A request sent on an unrecorded date has no day count.** The clock says so
  and names the field that stopped it, rather than assuming today, or zero.
* **The decision rung is unreachable until both reminders have gone out.** Day
  60 is not a date on which an auditor may conclude against a taxpayer nobody
  chased; where a reminder is overdue, the overdue reminder is what is due.

The three thresholds are the department's own service standard and live in
configuration. They are **not** a statutory period, and nothing composed from
this module may imply they are - Article 64(6)(a) of the Implementing
Regulations also says "twenty (20) days", and means the minimum notice the
Authority gives before an examination, which is a different thing entirely.

Days are counted on the calendar, because the platform holds no KSA holiday
calendar and inventing one would be a fabrication. Whatever counts them says
"calendar days" out loud.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from ..config import get_settings
from .enums import RequestStatus


class ResponseState(StrEnum):
    """Where one request stands, from the taxpayer's side."""

    #: Nothing has been sent. Distinct from every other value: there is no
    #: clock, and there is nothing to be on time for.
    NONE = "NONE"
    #: Sent, but the date it went out was never recorded - usually a letter
    #: entered after the fact. The clock cannot run, and says which field.
    SENT_DATE_UNKNOWN = "SENT_DATE_UNKNOWN"
    #: Inside the service standard.
    AWAITING = "AWAITING"
    #: Something responsive arrived and it does not reach everything asked for.
    #: A waiting state, not an action: it replaces the quiet rungs, never a due
    #: one, because the items still outstanding are still being chased.
    PARTIAL = "PARTIAL"
    FIRST_REMINDER_DUE = "FIRST_REMINDER_DUE"
    FIRST_REMINDER_SENT = "FIRST_REMINDER_SENT"
    SECOND_REMINDER_DUE = "SECOND_REMINDER_DUE"
    SECOND_REMINDER_SENT = "SECOND_REMINDER_SENT"
    #: Both reminders have gone and the standard has run out. The auditor
    #: decides what happens; nothing here decides it for them.
    DECISION_DUE = "DECISION_DUE"
    #: The auditor decided and recorded it. This request stops escalating.
    NON_RESPONSE_RECORDED = "NON_RESPONSE_RECORDED"
    #: Everything asked for is settled and the request closed.
    RECEIVED = "RECEIVED"


RESPONSE_STATE_LABELS: dict[ResponseState, str] = {
    ResponseState.NONE: "Not requested",
    ResponseState.SENT_DATE_UNKNOWN: "Sent date unknown",
    ResponseState.AWAITING: "Awaiting",
    ResponseState.PARTIAL: "Partial",
    ResponseState.FIRST_REMINDER_DUE: "Reminder 1 due",
    ResponseState.FIRST_REMINDER_SENT: "Reminder 1 sent",
    ResponseState.SECOND_REMINDER_DUE: "Reminder 2 due",
    ResponseState.SECOND_REMINDER_SENT: "Reminder 2 sent",
    ResponseState.DECISION_DUE: "Day 60 · decide",
    ResponseState.NON_RESPONSE_RECORDED: "Non-response recorded",
    ResponseState.RECEIVED: "Received",
}

#: Escalation order, quietest first. The case's own state is the worst of its
#: open requests, and "worst" has to mean something specific or two auditors
#: read the same caseload differently.
#:
#: A settled request outranks nothing. An unrecorded sent date sits above the
#: settled ones because somebody has to fill it in, and below the live clock
#: because it is a gap in our own record rather than the taxpayer's silence. A
#: recorded determination sits low on purpose: it was the auditor's decision,
#: it is not a job waiting for them.
RESPONSE_ORDER: tuple[ResponseState, ...] = (
    ResponseState.NONE,
    ResponseState.RECEIVED,
    ResponseState.NON_RESPONSE_RECORDED,
    ResponseState.SENT_DATE_UNKNOWN,
    ResponseState.AWAITING,
    ResponseState.PARTIAL,
    ResponseState.FIRST_REMINDER_SENT,
    ResponseState.SECOND_REMINDER_SENT,
    ResponseState.FIRST_REMINDER_DUE,
    ResponseState.SECOND_REMINDER_DUE,
    ResponseState.DECISION_DUE,
)

#: States that put a job in front of the auditor, as opposed to a wait.
#:
#: The distinction the caseload column exists for: "reminder due" is work,
#: "reminder sent" is a wait, and an audit manager scanning fifty rows needs to
#: see which is which without opening any of them.
ACTIONABLE: frozenset[ResponseState] = frozenset(
    {
        ResponseState.FIRST_REMINDER_DUE,
        ResponseState.SECOND_REMINDER_DUE,
        ResponseState.DECISION_DUE,
    }
)

#: Request statuses that mean a letter has actually gone to the taxpayer.
#: DRAFT and APPROVED have not, and a clock started on either would be counting
#: the auditor's own delay as though it were the taxpayer's.
LIVE_STATUSES: tuple[RequestStatus, ...] = (
    RequestStatus.SENT,
    RequestStatus.PARTIALLY_RECEIVED,
    RequestStatus.RECEIVED,
)


@dataclass(frozen=True, slots=True)
class Thresholds:
    """The department's service standard, in calendar days from the sent date.

    Configuration rather than constants, because these are an internal
    standard: a department that works to 15/30/45 changes an environment
    variable, and no letter, badge or report anywhere implies the numbers came
    from the Regulations.
    """

    first: int = 20
    second: int = 40
    decision: int = 60

    def __post_init__(self) -> None:
        if not 0 < self.first < self.second < self.decision:
            raise ValueError(
                "SLA thresholds must increase: first < second < decision, all above zero. "
                f"Got {self.first}/{self.second}/{self.decision}."
            )

    @classmethod
    def configured(cls) -> Thresholds:
        settings = get_settings()
        return cls(
            first=settings.sla_first_reminder_days,
            second=settings.sla_second_reminder_days,
            decision=settings.sla_decision_days,
        )

    def describe(self) -> str:
        return f"{self.first}/{self.second}/{self.decision} calendar days from the date sent"


@dataclass(frozen=True, slots=True)
class RequestFacts:
    """Everything the clock reads off one request.

    Assembled by the caller rather than queried here, so the arithmetic stays a
    pure function of stated facts and can be tested at every boundary without a
    database. The service layer builds these; this module never touches a
    session.
    """

    request_id: uuid.UUID
    request_number: str
    status: RequestStatus
    sent_at: datetime | None
    #: The date named in the letter. Not what the standard is measured from -
    #: the auditor can set it to anything - but shown beside the day count,
    #: because it is what the taxpayer was actually told.
    due_at: date | None = None
    closed_at: datetime | None = None
    #: Items still outstanding, and items asked for. Withdrawn items count in
    #: neither: an ask the auditor took back is not evidence of silence.
    outstanding: int = 0
    total: int = 0
    #: Reminder number to the date it was sent. Keyed by number rather than
    #: counted, because an unrelated follow-up letter would otherwise be
    #: miscounted as a reminder and silence the rung it did not satisfy.
    reminders: tuple[tuple[int, date], ...] = ()
    #: An agreed extension. A taxpayer who asked for longer and got it is not a
    #: non-responder, and escalating them anyway records nothing true.
    extension_until: date | None = None
    extension_reason: str = ""
    #: Suppresses the interruption, never the state. See :class:`Clock`.
    snoozed_until: date | None = None
    snooze_reason: str = ""
    #: When the auditor recorded what they decided at day 60.
    determined_at: datetime | None = None

    @property
    def reminder_dates(self) -> dict[int, date]:
        return dict(self.reminders)


@dataclass(frozen=True, slots=True)
class Clock:
    """One request's position against the standard."""

    request_id: uuid.UUID
    request_number: str
    state: ResponseState
    label: str
    #: Calendar days since the letter went out, or ``None`` where the clock
    #: could not run. ``None`` is never rendered as zero.
    days: int | None
    #: Why the clock could not run, and the field that stopped it. Empty
    #: whenever ``days`` is set.
    reason: str = ""
    field: str = ""
    sent_on: date | None = None
    #: What the letter told the taxpayer, which may not be any of the below.
    due_on: date | None = None
    first_due_on: date | None = None
    second_due_on: date | None = None
    decision_due_on: date | None = None
    outstanding: int = 0
    total: int = 0
    reminders_sent: tuple[int, ...] = ()
    #: Which reminder went out, and on what date. The numbers alone answer the
    #: ladder; the dates are what the next letter has to quote back, and a
    #: letter that cannot say "our reminder of 29 August" is one the taxpayer
    #: cannot check against their own record.
    reminders_on: tuple[tuple[int, date], ...] = ()
    extended_to: date | None = None
    extension_reason: str = ""
    snoozed_until: date | None = None
    snooze_reason: str = ""

    @property
    def actionable(self) -> bool:
        return self.state in ACTIONABLE

    @property
    def extended(self) -> bool:
        return self.extended_to is not None

    @property
    def snoozed(self) -> bool:
        """Whether the flag is currently deferred.

        Deliberately not part of :attr:`state`. Deferring an interruption and
        resolving it are different things, and a snooze that changed the state
        would take the case out of the counts an audit manager reads - which is
        the one thing the auditor pressing "not now" was not agreeing to.
        """
        return self.snoozed_until is not None

    @property
    def next_action_on(self) -> date | None:
        """The date the next unmet rung falls due, as a date for a diary."""
        sent = self.reminders_sent
        if 1 not in sent:
            return self.first_due_on
        if 2 not in sent:
            return self.second_due_on
        if self.state is not ResponseState.NON_RESPONSE_RECORDED:
            return self.decision_due_on
        return None


def _shift(facts: RequestFacts, sent_on: date, thresholds: Thresholds) -> int:
    """Days every rung moves by, where an extension was granted.

    An extension is a new date, not a number of days, so the shift is derived:
    enough to carry the first rung out to the agreed date, and the other two
    move with it so the ladder keeps its shape. An extension to a date the
    first rung had not yet reached shifts nothing - the taxpayer was given no
    more time than the standard already allowed them.
    """
    if facts.extension_until is None:
        return 0
    first_due = sent_on + timedelta(days=thresholds.first)
    return max(0, (facts.extension_until - first_due).days)


def _settled(facts: RequestFacts) -> bool:
    """Whether everything asked for has been dealt with.

    Read off the item counts rather than the request's own status, because the
    status is set by hand and the counts are computed from what arrived. Where
    a request names no items at all, its status is the only evidence there is.
    """
    if facts.total:
        return facts.outstanding == 0
    return facts.status in (RequestStatus.RECEIVED, RequestStatus.CLOSED)


def clock(
    facts: RequestFacts,
    *,
    today: date | None = None,
    thresholds: Thresholds | None = None,
) -> Clock:
    """Where one request stands today.

    Pure: the same facts and the same date always give the same answer, which
    is what lets the state be derived on every read instead of stored and
    refreshed.
    """
    today = today or datetime.now(UTC).date()
    thresholds = thresholds or Thresholds.configured()
    reminders = tuple(sorted(facts.reminder_dates))

    def built(state: ResponseState, **extra) -> Clock:
        return Clock(
            request_id=facts.request_id,
            request_number=facts.request_number,
            state=state,
            label=RESPONSE_STATE_LABELS[state],
            outstanding=facts.outstanding,
            total=facts.total,
            reminders_sent=reminders,
            reminders_on=tuple(sorted(facts.reminder_dates.items())),
            due_on=facts.due_at,
            extended_to=facts.extension_until,
            extension_reason=facts.extension_reason,
            snoozed_until=facts.snoozed_until
            if facts.snoozed_until and facts.snoozed_until >= today
            else None,
            snooze_reason=facts.snooze_reason,
            **extra,
        )

    if facts.status not in LIVE_STATUSES and facts.closed_at is None:
        # Drafted or approved, and never sent. There is no clock, and saying
        # "on time" here would be a verdict on a letter nobody has received.
        return built(ResponseState.NONE, days=None, reason="No request has been sent.")

    if facts.sent_at is None:
        return built(
            ResponseState.SENT_DATE_UNKNOWN,
            days=None,
            reason="The request is marked sent but carries no date, so no period can be measured.",
            field="sent_at",
        )

    sent_on = facts.sent_at.astimezone(UTC).date()
    days = (today - sent_on).days
    shift = _shift(facts, sent_on, thresholds)
    rungs = {
        "first_due_on": sent_on + timedelta(days=thresholds.first + shift),
        "second_due_on": sent_on + timedelta(days=thresholds.second + shift),
        "decision_due_on": sent_on + timedelta(days=thresholds.decision + shift),
    }
    common = {"days": days, "sent_on": sent_on, **rungs}

    if facts.determined_at is not None:
        return built(ResponseState.NON_RESPONSE_RECORDED, **common)

    if _settled(facts):
        return built(ResponseState.RECEIVED, **common)

    # A rung that is due is a job, and a job always shows: the auditor cannot
    # act on a state that tells them only that they are waiting. The reminders
    # are tested in order so that day 63 on a request nobody chased reports the
    # first reminder as overdue rather than offering a decision - reaching the
    # decision without having chased twice is not a position this platform will
    # put in front of an auditor.
    if days >= thresholds.first + shift and 1 not in reminders:
        return built(ResponseState.FIRST_REMINDER_DUE, **common)
    if days >= thresholds.second + shift and 2 not in reminders:
        return built(ResponseState.SECOND_REMINDER_DUE, **common)
    if days >= thresholds.decision + shift:
        return built(ResponseState.DECISION_DUE, **common)

    # Nothing is due, so the badge says the most informative true thing about
    # the wait. A part-answered request says so: "3 of 7" tells an auditor more
    # than "reminder 1 sent", and the two facts are both on the Clock anyway.
    if facts.total and 0 < facts.outstanding < facts.total:
        return built(ResponseState.PARTIAL, **common)
    if 2 in reminders:
        return built(ResponseState.SECOND_REMINDER_SENT, **common)
    if 1 in reminders:
        return built(ResponseState.FIRST_REMINDER_SENT, **common)
    return built(ResponseState.AWAITING, **common)


def worst(clocks: list[Clock]) -> Clock | None:
    """The clock a caseload row should show, out of a case's several.

    Ranked by :data:`RESPONSE_ORDER`, and where two share a rung the one that
    has waited longer wins - of two overdue reminders, the older is the one an
    auditor should see first.
    """
    if not clocks:
        return None
    return max(clocks, key=lambda c: (RESPONSE_ORDER.index(c.state), c.days or 0))


__all__ = [
    "ACTIONABLE",
    "LIVE_STATUSES",
    "RESPONSE_ORDER",
    "RESPONSE_STATE_LABELS",
    "Clock",
    "RequestFacts",
    "ResponseState",
    "Thresholds",
    "clock",
    "worst",
]
