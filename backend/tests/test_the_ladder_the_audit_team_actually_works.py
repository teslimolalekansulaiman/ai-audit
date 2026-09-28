"""The escalation ladder, as a configured list rather than three named fields.

The standard was a first reminder, a second, and a decision - three thresholds,
three pairs of states, three fields on a dataclass. The department works
something else: two gentle reminders a week apart, an escalation at three weeks,
then the finance officer and the chief executive five days apart after that.

A shape with a slot for "first" and a slot for "second" cannot hold that without
a third pair of fields and a fourth, and the next time they change their minds
it needs a fifth. So a rung carries its own day count, the tone of letter it
sends and who that letter goes to, and the ladder is however many of them are
configured. What is tested here is that nothing downstream counts on there being
two.
"""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.investigation.enums import RequestStatus
from app.investigation.sla import (
    ACTIONABLE,
    Audience,
    Ladder,
    RequestFacts,
    ResponseState,
    Tone,
    clock,
    parse_ladder,
    worst,
)

TODAY = date(2026, 9, 22)

#: What the audit team described, which is what a deployment runs.
THEIRS = Ladder.build(
    [
        (7, Tone.GENTLE, Audience.TAXPAYER),
        (14, Tone.GENTLE, Audience.TAXPAYER),
        (21, Tone.ESCALATION, Audience.TAXPAYER),
        (26, Tone.EXECUTIVE, Audience.CFO),
        (31, Tone.EXECUTIVE, Audience.CEO),
    ],
    36,
)


def _sent(days_ago: int) -> datetime:
    return datetime.combine(TODAY, time(9, 0), tzinfo=UTC) - timedelta(days=days_ago)


def facts(**overrides) -> RequestFacts:
    import uuid

    base = {
        "request_id": uuid.uuid4(),
        "request_number": "R-001",
        "status": RequestStatus.SENT,
        "sent_at": _sent(1),
        "outstanding": 7,
        "total": 7,
    }
    base.update(overrides)
    return RequestFacts(**base)


def at(day: int, *, sent_rungs: tuple[int, ...] = (), ladder: Ladder = THEIRS):
    """The clock on day ``day``, with those rungs' letters already out."""
    reminders = tuple((number, date(2026, 1, 1)) for number in sent_rungs)
    return clock(facts(sent_at=_sent(day), reminders=reminders), today=TODAY, ladder=ladder)


class TestTheLadderTheTeamDescribed:
    """Each rung falls due on the day they said it does, and says who it is to."""

    @pytest.mark.parametrize(
        ("day", "already", "rung", "label"),
        [
            (7, (), 1, "Reminder 1"),
            (14, (1,), 2, "Reminder 2"),
            (21, (1, 2), 3, "Escalation"),
            (26, (1, 2, 3), 4, "Escalation to the CFO"),
            (31, (1, 2, 3, 4), 5, "Escalation to the CEO"),
        ],
    )
    def test_each_rung_falls_due_on_its_day(self, day, already, rung, label):
        result = at(day, sent_rungs=already)
        assert result.state is ResponseState.RUNG_DUE
        assert result.rung == rung
        assert result.rung_label == label

    def test_the_day_before_a_rung_is_not_the_rung(self):
        assert at(6).state is not ResponseState.RUNG_DUE
        assert at(13, sent_rungs=(1,)).state is ResponseState.RUNG_SENT

    def test_the_decision_falls_after_every_rung(self):
        assert at(36, sent_rungs=(1, 2, 3, 4, 5)).state is ResponseState.DECISION_DUE

    def test_and_is_unreachable_while_a_rung_is_outstanding(self):
        """The fairness rule, and the reason it matters more with five rungs
        than it did with two: a taxpayer nobody escalated to is not a taxpayer
        anybody may conclude against."""
        result = at(90, sent_rungs=(1, 2, 3))
        assert result.state is ResponseState.RUNG_DUE
        assert result.rung == 4

    def test_a_taxpayer_nobody_chased_at_all_is_at_the_first_rung(self):
        result = at(200)
        assert result.rung == 1
        assert result.rung_tone is Tone.GENTLE


class TestWhoTheLetterGoesTo:
    """The two executive rungs write to somebody the case holds no address for.

    Not a gap to be filled with a schema before the department has said where
    those addresses come from - the auditor supplies one when the letter is
    drafted, and the screen has to know to ask."""

    def test_a_taxpayer_rung_needs_no_address_from_the_auditor(self):
        assert not at(7).needs_an_address
        assert at(7).rung_audience is Audience.TAXPAYER

    def test_the_finance_officer_rung_does(self):
        result = at(26, sent_rungs=(1, 2, 3))
        assert result.needs_an_address
        assert result.rung_audience is Audience.CFO

    def test_and_so_does_the_chief_executive(self):
        result = at(31, sent_rungs=(1, 2, 3, 4))
        assert result.needs_an_address
        assert result.rung_audience is Audience.CEO

    def test_a_rung_that_was_sent_asks_for_nothing(self):
        """The address is wanted at the moment of drafting. A rung already out
        is a wait, and a screen asking for an address there is asking twice."""
        assert not at(27, sent_rungs=(1, 2, 3, 4)).needs_an_address


class TestTheWholeLadderTravelsWithTheClock:
    def test_every_rung_carries_its_own_due_date(self):
        result = at(1)
        assert [number for number, _, _ in result.rung_dates] == [1, 2, 3, 4, 5]
        assert [label for _, label, _ in result.rung_dates] == [
            "Reminder 1",
            "Reminder 2",
            "Escalation",
            "Escalation to the CFO",
            "Escalation to the CEO",
        ]

    def test_the_dates_are_the_days_counted_from_when_it_was_sent(self):
        result = at(1)
        sent = result.sent_on
        assert [(due - sent).days for _, _, due in result.rung_dates] == [7, 14, 21, 26, 31]

    def test_the_next_action_walks_the_ladder(self):
        assert at(1).next_action_on == at(1).rung_dates[0][2]
        assert at(9, sent_rungs=(1,)).next_action_on == at(9).rung_dates[1][2]
        assert at(32, sent_rungs=(1, 2, 3, 4, 5)).next_action_on == at(32).decision_due_on

    def test_an_extension_moves_the_whole_ladder_and_keeps_its_shape(self):
        """A taxpayer given until a date is not a non-responder, and the rungs
        after the one they were given more time on move with it."""
        plain = at(1)
        moved = clock(
            facts(sent_at=_sent(1), extension_until=plain.rung_dates[0][2] + timedelta(days=10)),
            today=TODAY,
            ladder=THEIRS,
        )
        gaps = [(due - moved.sent_on).days for _, _, due in moved.rung_dates]
        assert gaps == [17, 24, 31, 36, 41]


class TestWhatTheCaseloadShows:
    def test_the_worse_rung_wins_between_two_requests_at_the_same_state(self):
        """Both are RUNG_DUE and they are not the same job: one is waiting on a
        gentle reminder, the other on a letter to the chief executive."""
        gentle = at(7)
        executive = at(31, sent_rungs=(1, 2, 3, 4))
        assert worst([gentle, executive]) is executive

    def test_a_due_rung_is_a_job_and_a_sent_one_is_a_wait(self):
        assert at(7).actionable
        assert not at(9, sent_rungs=(1,)).actionable
        assert ResponseState.RUNG_DUE in ACTIONABLE
        assert ResponseState.RUNG_SENT not in ACTIONABLE


class TestTheLadderIsConfiguration:
    def test_the_team_can_change_their_rhythm_without_a_code_change(self):
        steps = parse_ladder("5:GENTLE:TAXPAYER,10:EXECUTIVE:CEO")
        assert steps == [(5, Tone.GENTLE, Audience.TAXPAYER), (10, Tone.EXECUTIVE, Audience.CEO)]

    def test_a_step_that_cannot_be_read_stops_the_process(self):
        """Rather than being skipped. A ladder missing a rung escalates to the
        wrong person, or does not escalate at all, and both are worse than a
        deployment that refuses to start and says which step it could not read."""
        for bad in ("7:GENTLE", "seven:GENTLE:TAXPAYER", "7:FIRM:TAXPAYER", "7:GENTLE:BOARD", ""):
            with pytest.raises(ValueError):
                parse_ladder(bad)

    def test_the_configured_default_is_the_one_the_team_described(self):
        configured = Ladder.configured()
        assert [rung.days for rung in configured.rungs] == [7, 14, 21, 26, 31]
        assert [rung.audience for rung in configured.rungs] == [
            Audience.TAXPAYER,
            Audience.TAXPAYER,
            Audience.TAXPAYER,
            Audience.CFO,
            Audience.CEO,
        ]

    def test_the_standard_still_describes_itself_as_calendar_days(self):
        """Working days would need a KSA holiday calendar this platform does
        not hold, and inventing one would be a fabrication. The five-day gaps
        make it matter more than the twenty-day ones did, so it is said."""
        described = THEIRS.describe()
        assert "calendar days" in described
        assert "Escalation to the CFO at day 26" in described

    def test_a_ladder_names_its_rungs_from_its_own_shape(self):
        """ "Reminder 2" is only the second reminder if the rung before it was
        one. A department that drops the first gentle rung would otherwise send
        a letter whose subject line calls it the second of something that
        happened once."""
        one_gentle = Ladder.build(
            [(7, Tone.GENTLE, Audience.TAXPAYER), (14, Tone.ESCALATION, Audience.TAXPAYER)], 21
        )
        assert [rung.label for rung in one_gentle.rungs] == ["Reminder 1", "Escalation"]
