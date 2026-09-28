"""The response clock, at every boundary it has.

The cases worth guarding are not the ones in the middle. They are the three
where the honest answer is "no state" rather than a reassuring one, the rung
boundaries where a day either way changes what an auditor is asked to do, and
the two situations - an extension, a part answer - where escalating anyway
would put a record of nothing in front of somebody.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.investigation.enums import RequestStatus
from app.investigation.sla import (
    ACTIONABLE,
    RESPONSE_ORDER,
    RESPONSE_STATE_LABELS,
    Audience,
    Ladder,
    RequestFacts,
    ResponseState,
    Tone,
    clock,
    worst,
)

TODAY = date(2026, 9, 22)

#: Two gentle rungs and a decision, which is the ladder every day count in this
#: file was written against. The department's own ladder is longer now; what is
#: tested here is the arithmetic, which does not care how many rungs there are.
STANDARD = Ladder.build([(20, Tone.GENTLE, Audience.TAXPAYER), (40, Tone.GENTLE, Audience.TAXPAYER)], 60)


def due(result, number: int) -> date:
    """One rung's due date off a clock, by rung number."""
    return next(when for rung, _, when in result.rung_dates if rung == number)


def _sent(days_ago: int) -> datetime:
    return datetime.combine(TODAY, time(9, 0), tzinfo=UTC) - timedelta(days=days_ago)


def facts(**overrides) -> RequestFacts:
    """A sent request with everything outstanding, unless told otherwise."""
    base = {
        "request_id": uuid.uuid4(),
        "request_number": "R-001",
        "status": RequestStatus.SENT,
        "sent_at": _sent(10),
        "outstanding": 7,
        "total": 7,
    }
    base.update(overrides)
    return RequestFacts(**base)


def state(**overrides) -> ResponseState:
    return clock(facts(**overrides), today=TODAY, ladder=STANDARD).state


def standing(**overrides) -> tuple[ResponseState, int | None]:
    """The state and the rung it is about, which together are what a badge says."""
    result = clock(facts(**overrides), today=TODAY, ladder=STANDARD)
    return result.state, result.rung


class TestWhenTheClockCannotRun:
    """Three situations where the honest answer is not a day count."""

    def test_a_request_nobody_sent_has_no_state(self):
        result = clock(facts(status=RequestStatus.DRAFT, sent_at=None), today=TODAY, ladder=STANDARD)
        assert result.state is ResponseState.NONE
        assert result.days is None
        assert result.reason

    def test_an_approved_request_is_still_not_a_sent_one(self):
        # The auditor approving their own letter is not the taxpayer receiving
        # it, and a clock started here counts our delay as though it were theirs.
        assert state(status=RequestStatus.APPROVED, sent_at=None) is ResponseState.NONE

    def test_a_sent_request_with_no_date_names_the_field_that_stopped_it(self):
        result = clock(facts(sent_at=None), today=TODAY, ladder=STANDARD)
        assert result.state is ResponseState.SENT_DATE_UNKNOWN
        assert result.days is None
        assert result.field == "sent_at"
        assert "no date" in result.reason

    def test_a_missing_date_is_never_rendered_as_day_zero(self):
        # The defect this guards: a null date read as "today", which reports a
        # request sent months ago as comfortably inside the standard.
        assert clock(facts(sent_at=None), today=TODAY, ladder=STANDARD).days is None

    def test_nothing_sent_is_not_reported_as_on_time(self):
        quiet = {ResponseState.NONE, ResponseState.SENT_DATE_UNKNOWN}
        assert state(status=RequestStatus.DRAFT, sent_at=None) in quiet
        assert not (quiet & ACTIONABLE)


class TestTheRungs:
    def test_inside_the_standard_it_is_only_awaiting(self):
        assert state(sent_at=_sent(12)) is ResponseState.AWAITING

    def test_the_day_before_the_first_rung(self):
        assert state(sent_at=_sent(19)) is ResponseState.AWAITING

    def test_the_first_rung_falls_due_on_the_day_itself(self):
        assert standing(sent_at=_sent(20)) == (ResponseState.RUNG_DUE, 1)

    def test_a_sent_first_reminder_turns_the_job_back_into_a_wait(self):
        assert standing(sent_at=_sent(31), reminders=((1, date(2026, 9, 1)),)) == (ResponseState.RUNG_SENT, 1)

    def test_the_second_rung_needs_the_first_to_have_been_answered_for(self):
        assert standing(sent_at=_sent(44), reminders=((1, date(2026, 8, 29)),)) == (ResponseState.RUNG_DUE, 2)

    def test_the_decision_rung_once_both_reminders_have_gone(self):
        assert (
            state(
                sent_at=_sent(63),
                reminders=((1, date(2026, 7, 29)), (2, date(2026, 8, 18))),
            )
            is ResponseState.DECISION_DUE
        )

    def test_a_request_nobody_chased_does_not_reach_the_decision(self):
        # The fairness rule, and the one place the ladder is not simply a
        # function of elapsed days: day 63 on a request nobody reminded reports
        # the overdue first reminder. Offering to conclude against a taxpayer
        # who was never chased is not a position to put in front of an auditor.
        assert standing(sent_at=_sent(63)) == (ResponseState.RUNG_DUE, 1)

    def test_one_reminder_short_still_reports_the_missing_reminder(self):
        assert standing(sent_at=_sent(75), reminders=((1, date(2026, 7, 29)),)) == (ResponseState.RUNG_DUE, 2)

    def test_a_due_rung_beats_a_part_answer(self):
        # Something arriving does not settle the items that did not.
        assert standing(sent_at=_sent(25), outstanding=4) == (ResponseState.RUNG_DUE, 1)

    def test_a_part_answer_beats_a_quiet_wait(self):
        result = clock(facts(sent_at=_sent(12), outstanding=4), today=TODAY, ladder=STANDARD)
        assert result.state is ResponseState.PARTIAL
        assert (result.outstanding, result.total) == (4, 7)

    def test_everything_settled_reads_as_received(self):
        assert state(sent_at=_sent(51), outstanding=0) is ResponseState.RECEIVED

    def test_a_request_with_no_items_falls_back_to_its_own_status(self):
        assert (
            state(sent_at=_sent(51), status=RequestStatus.RECEIVED, outstanding=0, total=0)
            is ResponseState.RECEIVED
        )

    def test_a_recorded_determination_stops_the_escalation(self):
        assert (
            state(
                sent_at=_sent(80),
                reminders=((1, date(2026, 7, 29)), (2, date(2026, 8, 18))),
                determined_at=datetime(2026, 9, 11, tzinfo=UTC),
            )
            is ResponseState.NON_RESPONSE_RECORDED
        )

    def test_a_determination_outranks_a_due_rung(self):
        # Decided is decided. A request whose reminders were never sent but
        # whose position the auditor recorded is not still asking for a letter.
        assert (
            state(sent_at=_sent(80), determined_at=datetime(2026, 9, 11, tzinfo=UTC))
            is ResponseState.NON_RESPONSE_RECORDED
        )


class TestAnExtensionIsNotASilence:
    def test_an_extension_moves_every_rung_by_the_same_amount(self):
        result = clock(
            facts(sent_at=_sent(25), extension_until=date(2026, 10, 12)),
            today=TODAY,
            ladder=STANDARD,
        )
        # Sent 28 Aug; the first rung fell on 17 Sep and was pushed to 12 Oct,
        # which is 25 days, so all three carry the same shift.
        assert due(result, 1) == date(2026, 10, 12)
        assert (due(result, 2) - due(result, 1)).days == 20
        assert (result.decision_due_on - due(result, 2)).days == 20

    def test_a_granted_extension_takes_the_job_off_the_auditor(self):
        assert state(sent_at=_sent(25), extension_until=date(2026, 10, 12)) is ResponseState.AWAITING

    def test_an_extension_inside_the_standard_grants_nothing(self):
        # Agreeing a date the taxpayer already had is not more time, and must
        # not quietly push the ladder out.
        before = clock(facts(sent_at=_sent(5)), today=TODAY, ladder=STANDARD)
        after = clock(
            facts(sent_at=_sent(5), extension_until=date(2026, 9, 20)),
            today=TODAY,
            ladder=STANDARD,
        )
        assert due(before, 1) == due(after, 1)

    def test_the_reason_travels_with_it(self):
        result = clock(
            facts(extension_until=date(2026, 10, 12), extension_reason="Agreed by telephone."),
            today=TODAY,
            ladder=STANDARD,
        )
        assert result.extended
        assert result.extension_reason == "Agreed by telephone."


class TestASnoozeDefersTheInterruptionAndNothingElse:
    def test_the_state_is_unchanged(self):
        overdue = facts(sent_at=_sent(63), reminders=((1, date(2026, 7, 29)), (2, date(2026, 8, 18))))
        plain = clock(overdue, today=TODAY, ladder=STANDARD)
        snoozed = clock(
            facts(
                sent_at=overdue.sent_at,
                reminders=overdue.reminders,
                snoozed_until=date(2026, 9, 29),
                snooze_reason="Waiting on the taxpayer's agent.",
            ),
            today=TODAY,
            ladder=STANDARD,
        )
        assert snoozed.state is plain.state is ResponseState.DECISION_DUE
        assert snoozed.actionable
        assert snoozed.snoozed

    def test_a_snooze_that_has_run_out_no_longer_defers(self):
        result = clock(
            facts(sent_at=_sent(63), snoozed_until=date(2026, 9, 1)),
            today=TODAY,
            ladder=STANDARD,
        )
        assert not result.snoozed
        assert result.snoozed_until is None


class TestTheDatesAnAuditorPutsInADiary:
    def test_each_rung_has_a_real_date(self):
        result = clock(facts(sent_at=_sent(10)), today=TODAY, ladder=STANDARD)
        assert result.sent_on == date(2026, 9, 12)
        assert due(result, 1) == date(2026, 10, 2)
        assert due(result, 2) == date(2026, 10, 22)
        assert result.decision_due_on == date(2026, 11, 11)

    def test_the_next_action_is_the_first_unmet_rung(self):
        result = clock(facts(sent_at=_sent(10)), today=TODAY, ladder=STANDARD)
        assert result.next_action_on == due(result, 1)

        chased = clock(
            facts(sent_at=_sent(31), reminders=((1, date(2026, 9, 1)),)),
            today=TODAY,
            ladder=STANDARD,
        )
        assert chased.next_action_on == due(chased, 2)

    def test_a_decided_request_has_no_next_action(self):
        result = clock(
            facts(
                sent_at=_sent(80),
                reminders=((1, date(2026, 7, 29)), (2, date(2026, 8, 18))),
                determined_at=datetime(2026, 9, 11, tzinfo=UTC),
            ),
            today=TODAY,
            ladder=STANDARD,
        )
        assert result.next_action_on is None

    def test_the_letters_own_due_date_is_carried_separately(self):
        # What the taxpayer was told, which the auditor may have set to
        # anything, is never conflated with what the standard measures.
        result = clock(facts(sent_at=_sent(10), due_at=date(2026, 12, 31)), today=TODAY, ladder=STANDARD)
        assert result.due_on == date(2026, 12, 31)
        assert due(result, 1) == date(2026, 10, 2)


class TestWhichOfACasesRequestsTheRowShows:
    def test_the_worst_one(self):
        quiet = clock(facts(sent_at=_sent(12)), today=TODAY, ladder=STANDARD)
        loud = clock(
            facts(
                request_number="R-002",
                sent_at=_sent(44),
                reminders=((1, date(2026, 8, 29)),),
            ),
            today=TODAY,
            ladder=STANDARD,
        )
        assert worst([quiet, loud]) is loud
        assert worst([loud, quiet]) is loud

    def test_two_on_the_same_rung_are_split_by_who_has_waited_longer(self):
        older = clock(facts(sent_at=_sent(44)), today=TODAY, ladder=STANDARD)
        newer = clock(facts(request_number="R-002", sent_at=_sent(22)), today=TODAY, ladder=STANDARD)
        assert older.state is newer.state is ResponseState.RUNG_DUE
        assert worst([newer, older]) is older

    def test_a_case_with_no_requests_shows_nothing(self):
        assert worst([]) is None

    def test_a_live_clock_outranks_a_settled_one(self):
        settled = clock(facts(sent_at=_sent(70), outstanding=0), today=TODAY, ladder=STANDARD)
        live = clock(facts(request_number="R-002", sent_at=_sent(3)), today=TODAY, ladder=STANDARD)
        assert worst([settled, live]) is live


class TestTheVocabularyCannotDrift:
    """No state reaches a screen with nothing to say.

    Two of them have no entry in the static table on purpose: what a rung state
    says is the rung's own name, so a ladder the department reconfigured cannot
    keep printing the name of a rung it no longer has. The guarantee is the
    same - the label is never empty - and it is checked where it is composed.
    """

    def test_every_state_that_can_have_a_fixed_label_has_one(self):
        assert set(RESPONSE_STATE_LABELS) == set(ResponseState) - {
            ResponseState.RUNG_DUE,
            ResponseState.RUNG_SENT,
        }

    def test_and_the_rung_states_compose_theirs_from_the_rung(self):
        due = clock(facts(sent_at=_sent(25)), today=TODAY, ladder=STANDARD)
        sent = clock(
            facts(sent_at=_sent(25), reminders=((1, date(2026, 9, 1)),), outstanding=7),
            today=TODAY,
            ladder=STANDARD,
        )
        assert due.label == "Reminder 1 due"
        assert sent.label == "Reminder 1 sent"

    def test_a_reconfigured_ladder_changes_what_the_badge_says(self):
        # The reason the label is not a constant: a department that escalates to
        # the chief executive gets a badge that says so, without a code change.
        executive = Ladder.build([(20, Tone.EXECUTIVE, Audience.CEO)], 40)
        result = clock(facts(sent_at=_sent(25)), today=TODAY, ladder=executive)
        assert result.label == "Escalation to the CEO due"
        assert result.needs_an_address

    def test_every_state_has_a_place_in_the_order(self):
        # Without this, a state added later sorts by accident and the caseload
        # quietly shows the wrong request on a case that has several.
        assert set(RESPONSE_ORDER) == set(ResponseState)
        assert len(RESPONSE_ORDER) == len(set(RESPONSE_ORDER))

    def test_the_actionable_states_are_the_ones_that_are_due(self):
        assert ACTIONABLE == {ResponseState.RUNG_DUE, ResponseState.DECISION_DUE}

    def test_the_order_puts_the_jobs_above_the_waits(self):
        jobs = min(RESPONSE_ORDER.index(s) for s in ACTIONABLE)
        waits = max(
            RESPONSE_ORDER.index(s)
            for s in (ResponseState.AWAITING, ResponseState.PARTIAL, ResponseState.RUNG_SENT)
        )
        assert jobs > waits


class TestTheStandardIsConfiguration:
    def test_a_department_can_work_to_its_own(self):
        tighter = Ladder.build(
            [(10, Tone.GENTLE, Audience.TAXPAYER), (20, Tone.GENTLE, Audience.TAXPAYER)], 30
        )
        assert clock(facts(sent_at=_sent(12)), today=TODAY, ladder=tighter).state is ResponseState.RUNG_DUE

    @pytest.mark.parametrize("bad", [[40, 20], [0, 40], [20, 20], [-5, 40]])
    def test_rung_days_that_do_not_increase_are_refused(self, bad):
        with pytest.raises(ValueError, match="must increase"):
            Ladder.build([(day, Tone.GENTLE, Audience.TAXPAYER) for day in bad], 99)

    def test_a_decision_before_the_last_rung_is_refused(self):
        # It would offer a conclusion against a taxpayer the ladder had not
        # finished chasing, which is the one position this module refuses.
        with pytest.raises(ValueError, match="after the last rung"):
            Ladder.build([(20, Tone.GENTLE, Audience.TAXPAYER)], 10)

    def test_a_ladder_with_no_rungs_is_refused(self):
        with pytest.raises(ValueError, match="no rungs"):
            Ladder.build([], 30)

    def test_the_standard_describes_itself_as_calendar_days(self):
        # Whatever renders this must never let it read as a statutory period.
        assert "calendar days" in STANDARD.describe()
