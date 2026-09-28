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
* **The decision rung is unreachable until every rung above it has gone out.**
  The end of the standard is not a date on which an auditor may conclude
  against a taxpayer nobody chased; where a rung is overdue, the overdue rung
  is what is due.

The ladder is the department's own service standard and lives in configuration.
It is **not** a statutory period, and nothing composed from this module may
imply it is - Article 64(6)(a) of the Implementing Regulations also says
"twenty (20) days", and means the minimum notice the Authority gives before an
examination, which is a different thing entirely.

**The ladder is data, not three named fields.** It was first and second and
decide, because that was the standard the department described. The one they
actually work is two gentle reminders, an escalation, then the finance officer
and the chief executive in turn - and a shape with a slot for "first" and a
slot for "second" cannot hold it without a third pair of fields, and a fourth.
So a rung carries its own day count, the tone of letter it sends and who that
letter goes to, and the ladder is however many of them the department
configures. What changes when they change their minds again is a setting.

Days are counted on the calendar, because the platform holds no KSA holiday
calendar and inventing one would be a fabrication. Whatever counts them says
"calendar days" out loud.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from ..config import get_settings
from .enums import RequestStatus


class Tone(StrEnum):
    """What kind of letter a rung sends.

    Not a severity score. It decides which template composes the letter and how
    it reads: a gentle reminder assumes the first one went to the wrong mailbox,
    an escalation says what happens next, and an executive letter is addressed
    to somebody who was not party to the correspondence and has to be told what
    it is about before being told it is late.
    """

    GENTLE = "GENTLE"
    ESCALATION = "ESCALATION"
    EXECUTIVE = "EXECUTIVE"


class Audience(StrEnum):
    """Who a rung writes to.

    The taxpayer's own contact is on the case. The two executive addresses are
    not: a finance officer's email is not a fact this platform holds about a
    company, and inventing a place to keep one before the department has said
    where it comes from would be a schema built on a guess. The auditor supplies
    it when the letter goes out, and the record keeps what they used.
    """

    TAXPAYER = "TAXPAYER"
    CFO = "CFO"
    CEO = "CEO"


AUDIENCE_LABELS: dict[Audience, str] = {
    Audience.TAXPAYER: "the taxpayer",
    Audience.CFO: "the CFO",
    Audience.CEO: "the CEO",
}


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
    #: A rung of the ladder has fallen due and its letter has not gone out.
    #: Which rung is on the clock, not in the state: a five-rung ladder under
    #: the old shape needed ten enum values, and a six-rung one would need
    #: twelve and another migration.
    RUNG_DUE = "RUNG_DUE"
    #: The most recent rung's letter went out and the next has not fallen due.
    RUNG_SENT = "RUNG_SENT"
    #: Every rung has gone and the standard has run out. The auditor decides
    #: what happens; nothing here decides it for them.
    DECISION_DUE = "DECISION_DUE"
    #: The auditor decided and recorded it. This request stops escalating.
    NON_RESPONSE_RECORDED = "NON_RESPONSE_RECORDED"
    #: Everything asked for is settled and the request closed.
    RECEIVED = "RECEIVED"


#: Labels for the states that have one regardless of the ladder. The two rung
#: states do not: what they say depends on which rung, so they are composed per
#: clock from that rung's own name and are absent here on purpose.
RESPONSE_STATE_LABELS: dict[ResponseState, str] = {
    ResponseState.NONE: "Not requested",
    ResponseState.SENT_DATE_UNKNOWN: "Sent date unknown",
    ResponseState.AWAITING: "Awaiting",
    ResponseState.PARTIAL: "Partial",
    ResponseState.DECISION_DUE: "Decide",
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
#: Two rungs of one state are ranked by rung number, in :func:`worst`. A case
#: at the chief executive's letter and one at the first gentle reminder are both
#: RUNG_DUE and are not the same job.
RESPONSE_ORDER: tuple[ResponseState, ...] = (
    ResponseState.NONE,
    ResponseState.RECEIVED,
    ResponseState.NON_RESPONSE_RECORDED,
    ResponseState.SENT_DATE_UNKNOWN,
    ResponseState.AWAITING,
    ResponseState.PARTIAL,
    ResponseState.RUNG_SENT,
    ResponseState.RUNG_DUE,
    ResponseState.DECISION_DUE,
)

#: States that put a job in front of the auditor, as opposed to a wait.
#:
#: The distinction the caseload column exists for: "reminder due" is work,
#: "reminder sent" is a wait, and an audit manager scanning fifty rows needs to
#: see which is which without opening any of them.
ACTIONABLE: frozenset[ResponseState] = frozenset({ResponseState.RUNG_DUE, ResponseState.DECISION_DUE})

#: Request statuses that mean a letter has actually gone to the taxpayer.
#: DRAFT and APPROVED have not, and a clock started on either would be counting
#: the auditor's own delay as though it were the taxpayer's.
LIVE_STATUSES: tuple[RequestStatus, ...] = (
    RequestStatus.SENT,
    RequestStatus.PARTIALLY_RECEIVED,
    RequestStatus.RECEIVED,
)


@dataclass(frozen=True, slots=True)
class Rung:
    """One step of the escalation ladder."""

    #: 1-based, and what ``Correspondence.reminder_number`` carries. Stated
    #: rather than counted from the letters on the request: an auditor who
    #: writes about something else produces a letter that counting would take
    #: for a rung, and the rung it never satisfied would fall silent.
    number: int
    #: Calendar days from the request's sent date.
    days: int
    tone: Tone
    audience: Audience
    #: What this rung is called, on a badge and in a letter's subject line.
    #: Composed by :meth:`Ladder.build` from the ladder's shape, because "the
    #: second reminder" is only the second if the one before it was a reminder.
    label: str = ""

    @property
    def executive(self) -> bool:
        """Whether this writes to somebody the correspondence has not involved.

        The one thing about a rung that changes what the platform needs from the
        auditor rather than what it writes: an address it does not hold.
        """
        return self.audience is not Audience.TAXPAYER


@dataclass(frozen=True, slots=True)
class Ladder:
    """The department's service standard, in calendar days from the sent date.

    Configuration rather than constants, because this is an internal standard: a
    department that changes its rhythm changes an environment variable, and no
    letter, badge or report anywhere implies the numbers came from the
    Regulations.
    """

    rungs: tuple[Rung, ...]
    #: Days at which the decision falls due. After the last rung, always: a
    #: decision reachable before the taxpayer has been chased to the end of the
    #: ladder is the one position this module will not put an auditor in.
    decision: int

    def __post_init__(self) -> None:
        if not self.rungs:
            raise ValueError("A ladder with no rungs would escalate to a decision nobody chased.")
        days = [rung.days for rung in self.rungs]
        if days[0] <= 0 or any(b <= a for a, b in zip(days, days[1:], strict=False)):
            raise ValueError(f"Ladder days must increase and start above zero. Got {days}.")
        if self.decision <= days[-1]:
            raise ValueError(
                f"The decision must fall after the last rung. Got {self.decision} against {days[-1]}."
            )
        if [rung.number for rung in self.rungs] != list(range(1, len(self.rungs) + 1)):
            raise ValueError("Rungs must be numbered 1..n with no gaps.")

    @classmethod
    def build(cls, steps: Sequence[tuple[int, Tone, Audience]], decision: int) -> Ladder:
        """A ladder from its steps, with each rung's name derived from the shape.

        The name is derived rather than configured because it has to agree with
        the ladder around it. "Reminder 2" is only the second reminder if the
        rung before it was also a reminder, and a department that drops the
        first gentle rung would otherwise be sending a letter whose subject line
        says it is the second of something that happened once.
        """
        seen: dict[Tone, int] = {}
        rungs = []
        for index, (days, tone, audience) in enumerate(steps, start=1):
            seen[tone] = seen.get(tone, 0) + 1
            rungs.append(Rung(index, days, tone, audience, _rung_label(tone, audience, seen[tone])))
        return cls(tuple(rungs), decision)

    @classmethod
    def configured(cls) -> Ladder:
        settings = get_settings()
        return cls.build(parse_ladder(settings.sla_ladder), settings.sla_decision_days)

    def rung(self, number: int) -> Rung | None:
        return next((rung for rung in self.rungs if rung.number == number), None)

    def describe(self) -> str:
        parts = [f"{rung.label} at day {rung.days}" for rung in self.rungs]
        return f"{', '.join(parts)}, decision at day {self.decision} - calendar days from the date sent"


def _rung_label(tone: Tone, audience: Audience, nth: int) -> str:
    if tone is Tone.EXECUTIVE:
        return f"Escalation to {AUDIENCE_LABELS[audience]}"
    if tone is Tone.ESCALATION:
        return "Escalation" if nth == 1 else f"Escalation {nth}"
    return f"Reminder {nth}"


def parse_ladder(text: str) -> list[tuple[int, Tone, Audience]]:
    """``"7:GENTLE:TAXPAYER,14:GENTLE:TAXPAYER"`` into steps.

    Strict, and the strictness is the point: a misconfigured ladder is a case
    that escalates to the wrong person or does not escalate at all, and either
    is worse than a deployment that refuses to start and says which step it
    could not read.
    """
    steps: list[tuple[int, Tone, Audience]] = []
    for part in (piece.strip() for piece in text.split(",") if piece.strip()):
        fields = [field.strip() for field in part.split(":")]
        if len(fields) != 3:
            raise ValueError(f"A ladder step is days:tone:audience. Could not read {part!r}.")
        days, tone, audience = fields
        if not days.isdigit():
            raise ValueError(f"A ladder step's days must be a whole number. Got {days!r} in {part!r}.")
        try:
            steps.append((int(days), Tone(tone.upper()), Audience(audience.upper())))
        except ValueError as error:
            raise ValueError(f"Could not read the ladder step {part!r}: {error}") from error
    if not steps:
        raise ValueError("The ladder is empty. At least one rung has to be configured.")
    return steps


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
    #: Every rung's own due date, in order: number, label, date. The whole
    #: ladder rather than the next step, because a screen showing one date
    #: cannot say what comes after it - and what comes after an escalation to
    #: the taxpayer is a letter to their finance officer, which an auditor
    #: deciding whether to grant more time needs to see before they decide.
    rung_dates: tuple[tuple[int, str, date], ...] = ()
    decision_due_on: date | None = None
    #: The rung this clock is about: the one that is due, or the last one sent.
    #: None wherever no rung is in play.
    rung: int | None = None
    rung_label: str = ""
    rung_tone: Tone | None = None
    rung_audience: Audience | None = None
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
    def needs_an_address(self) -> bool:
        """Whether the rung now due writes to somebody the case does not hold.

        The executive rungs do: a finance officer's address is not a fact this
        platform keeps about a company. The screen asks for it at the moment the
        letter is drafted rather than demanding one up front on every case,
        because most cases never escalate that far.
        """
        return self.state is ResponseState.RUNG_DUE and self.rung_audience not in (
            None,
            Audience.TAXPAYER,
        )

    @property
    def next_action_on(self) -> date | None:
        """The date the next unmet rung falls due, as a date for a diary."""
        sent = set(self.reminders_sent)
        for number, _, due in self.rung_dates:
            if number not in sent:
                return due
        if self.state is not ResponseState.NON_RESPONSE_RECORDED:
            return self.decision_due_on
        return None


def _shift(facts: RequestFacts, sent_on: date, ladder: Ladder) -> int:
    """Days every rung moves by, where an extension was granted.

    An extension is a new date, not a number of days, so the shift is derived:
    enough to carry the first rung out to the agreed date, and the rest move
    with it so the ladder keeps its shape. An extension to a date the first rung
    had not yet reached shifts nothing - the taxpayer was given no more time
    than the standard already allowed them.
    """
    if facts.extension_until is None:
        return 0
    first_due = sent_on + timedelta(days=ladder.rungs[0].days)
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
    ladder: Ladder | None = None,
) -> Clock:
    """Where one request stands today.

    Pure: the same facts and the same date always give the same answer, which
    is what lets the state be derived on every read instead of stored and
    refreshed.
    """
    today = today or datetime.now(UTC).date()
    ladder = ladder or Ladder.configured()
    reminders = tuple(sorted(facts.reminder_dates))

    def built(state: ResponseState, *, step: Rung | None = None, **extra) -> Clock:
        return Clock(
            request_id=facts.request_id,
            request_number=facts.request_number,
            state=state,
            label=_label(state, step),
            rung=step.number if step else None,
            rung_label=step.label if step else "",
            rung_tone=step.tone if step else None,
            rung_audience=step.audience if step else None,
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
    shift = _shift(facts, sent_on, ladder)
    common = {
        "days": days,
        "sent_on": sent_on,
        "rung_dates": tuple(
            (rung.number, rung.label, sent_on + timedelta(days=rung.days + shift)) for rung in ladder.rungs
        ),
        "decision_due_on": sent_on + timedelta(days=ladder.decision + shift),
    }

    if facts.determined_at is not None:
        return built(ResponseState.NON_RESPONSE_RECORDED, **common)

    if _settled(facts):
        return built(ResponseState.RECEIVED, **common)

    # A rung that is due is a job, and a job always shows: the auditor cannot
    # act on a state that tells them only that they are waiting. The rungs are
    # tested in order, lowest first, so a request nobody chased at all reports
    # the first gentle reminder as overdue rather than jumping to the chief
    # executive - escalating past the rungs nobody climbed is not a position
    # this platform will put an auditor in, whatever the day count says.
    for step in ladder.rungs:
        if days >= step.days + shift and step.number not in reminders:
            return built(ResponseState.RUNG_DUE, step=step, **common)
    if days >= ladder.decision + shift:
        return built(ResponseState.DECISION_DUE, **common)

    # Nothing is due, so the badge says the most informative true thing about
    # the wait. A part-answered request says so: "3 of 7" tells an auditor more
    # than "reminder 1 sent", and the two facts are both on the Clock anyway.
    if facts.total and 0 < facts.outstanding < facts.total:
        return built(ResponseState.PARTIAL, **common)
    if reminders:
        return built(ResponseState.RUNG_SENT, step=ladder.rung(max(reminders)), **common)
    return built(ResponseState.AWAITING, **common)


def worst(clocks: list[Clock]) -> Clock | None:
    """The clock a caseload row should show, out of a case's several.

    Ranked by :data:`RESPONSE_ORDER`, and where two share a rung the one that
    has waited longer wins - of two overdue reminders, the older is the one an
    auditor should see first.
    """
    if not clocks:
        return None
    # The rung breaks the tie inside a state. Two requests are both RUNG_DUE and
    # are not the same job when one is waiting on a gentle reminder and the
    # other on a letter to the chief executive.
    return max(clocks, key=lambda c: (RESPONSE_ORDER.index(c.state), c.rung or 0, c.days or 0))


def _label(state: ResponseState, step: Rung | None) -> str:
    """What the badge says.

    The rung states have no fixed label: what they say is the rung's own name,
    and a ladder the department reconfigured would otherwise keep printing the
    name of a rung it no longer has.
    """
    if step is None:
        return RESPONSE_STATE_LABELS[state]
    return f"{step.label} due" if state is ResponseState.RUNG_DUE else f"{step.label} sent"


__all__ = [
    "ACTIONABLE",
    "AUDIENCE_LABELS",
    "LIVE_STATUSES",
    "RESPONSE_ORDER",
    "RESPONSE_STATE_LABELS",
    "Audience",
    "Clock",
    "Ladder",
    "RequestFacts",
    "ResponseState",
    "Rung",
    "Tone",
    "clock",
    "parse_ladder",
    "worst",
]
