"""What a running round is doing, while it is doing it.

A round takes minutes: the rules are quick, and then every flag is reasoned
about by a model one at a time. Without this the screen shows a spinner for the
whole of it, and an auditor cannot tell a long job from a stuck one - which is
the question they actually have.

Held in memory rather than in the database on purpose. This is the state of a
request that is still in flight; it has no meaning once the round has finished,
and writing it would mean a row per step and a migration to carry information
that is stale the moment the process restarts. The consequence is the honest
one: after a restart a round in progress reports nothing rather than something
wrong, and the round itself is unaffected because its result is what is stored.

One thing here *is* worth keeping, and it was being thrown away with the rest.
"Currently on step four" is meaningless after a restart; "the rules phase took
ninety-seven seconds" is true forever. Two different facts were sharing one
structure because both arrive at the same moment.

So the clock is read at every boundary - which this already knows, because it
is told when each phase begins - and :func:`elapsed` hands the durations to the
caller at the end, to store on the round. Nothing here writes to the database:
the caller does, once, with a dict. That is what makes it a property of the
round rather than a log line, and it is the difference between "why was that
round slow" being answerable and being a matter of opinion.

Why it was needed: every estimate of where a round spends its time had been
arithmetic over the latencies of the model calls it makes, and the phase that
runs the deterministic rules makes none. It was absent from the model entirely,
and nothing measured the whole to catch it.
"""

import time
import uuid
from dataclasses import asdict, dataclass, field
from threading import Lock


@dataclass(frozen=True, slots=True)
class Step:
    """One phase of a round, and how far through it the work is."""

    key: str
    #: Written for the auditor, not the log. Says what is happening now.
    label: str
    #: Set only where a phase repeats over a known number of items, so the
    #: screen can say "4 of 11" rather than implying a single long operation.
    done: int = 0
    total: int = 0
    #: A monotonic reading, not a wall-clock time. The question asked of it is
    #: only ever "how long did this take", and a wall clock that is corrected
    #: mid-round - by NTP, or by a daylight-saving change - answers it with a
    #: duration that is wrong or negative.
    started: float = field(default_factory=time.monotonic)

    def as_dict(self) -> dict[str, object]:
        # `started` is deliberately absent: this is what the polling screen
        # reads, and a monotonic reading means nothing outside this process.
        shown = asdict(self)
        shown.pop("started", None)
        return shown


@dataclass(slots=True)
class RoundProgress:
    """The steps a round has reached, oldest first."""

    running: bool = True
    steps: list[Step] = field(default_factory=list)
    #: When the round stopped, monotonic. Closes the last phase, which nothing
    #: else does - every other phase is ended by the next one starting, and the
    #: last one has no next. Left None while the round is in flight.
    finished: float | None = None

    def as_dict(self) -> dict[str, object]:
        """What the polling screen reads, with how long each phase has taken.

        The durations were computed here already and handed only to the caller
        storing them on the round - which meant the screen an auditor watches
        for eight minutes could not say which of the phases the eight minutes
        was, and a round that failed never stored them at all. The same numbers
        go to the screen now, live: a phase climbing is the answer to "is this
        working or stuck", and the phase it stopped in is the answer to "why
        was that slow".

        Summed by key, as :meth:`seconds` computes it, so a phase that ran
        twice reports what it cost in total rather than only its last visit.
        """
        spent = self.seconds()
        return {
            "running": self.running,
            "steps": [{**step.as_dict(), "seconds": spent.get(step.key, 0.0)} for step in self.steps],
        }

    def seconds(self) -> dict[str, float]:
        """How long each phase took, in the order they ran.

        A phase ends when the next one begins, so the durations come from the
        gaps between the starts rather than from anything each phase reports
        about itself - which is what makes this correct without every call site
        having to remember to close what it opened.

        A round still running measures its current phase up to now, so a poll
        mid-round shows a phase climbing rather than nothing. Rounded to a
        tenth: the numbers are read by a person deciding where the minutes go,
        and a duration to the microsecond invites a precision the measurement
        does not have.
        """
        end = self.finished if self.finished is not None else time.monotonic()
        out: dict[str, float] = {}
        for index, step_ in enumerate(self.steps):
            closes_at = self.steps[index + 1].started if index + 1 < len(self.steps) else end
            # Repeated keys are summed rather than overwritten. Nothing does
            # this today, but a phase that ran twice reporting only its second
            # visit would understate the round without saying so.
            out[step_.key] = round(out.get(step_.key, 0.0) + max(0.0, closes_at - step_.started), 1)
        return out


#: One entry per case with a round in flight. Small, and cleared when it ends.
_progress: dict[uuid.UUID, RoundProgress] = {}
_lock = Lock()


def begin(case_id: uuid.UUID) -> None:
    """Starts a fresh record, discarding whatever a previous round left."""
    with _lock:
        _progress[case_id] = RoundProgress()


def step(case_id: uuid.UUID, key: str, label: str, *, done: int = 0, total: int = 0) -> None:
    """Records a phase, or updates the counter on the phase already running.

    Updating in place rather than appending keeps the list to one entry per
    phase while a counter climbs, so the screen shows a step advancing instead
    of a hundred lines scrolling past.

    An in-place update carries the original `started` forward. A phase that
    reports "4 of 11" is the same phase it was at "3 of 11", and taking a fresh
    reading on each update would time the gap between the last two items rather
    than the phase - which on the phase with the most items is the phase whose
    duration matters most.
    """
    with _lock:
        current = _progress.get(case_id)
        if current is None:
            current = _progress[case_id] = RoundProgress()
        if current.steps and current.steps[-1].key == key:
            current.steps[-1] = Step(
                key=key, label=label, done=done, total=total, started=current.steps[-1].started
            )
            return
        current.steps.append(Step(key=key, label=label, done=done, total=total))


def finish(case_id: uuid.UUID) -> None:
    """Marks the round done. The steps stay, so the last poll sees the end.

    Stamped once. A second call - the round endpoint's `finally` after a clear,
    say - must not stretch the last phase to cover the time in between.
    """
    with _lock:
        current = _progress.get(case_id)
        if current is not None:
            current.running = False
            if current.finished is None:
                current.finished = time.monotonic()


def elapsed(case_id: uuid.UUID) -> dict[str, float]:
    """How long each phase of this case's round took, for storing on it.

    Empty for a case with no round recorded, which is the same answer as a
    round that recorded no phases: there is nothing to say about where the time
    went. An empty dict stored on a round says exactly that, and is honest in a
    way that a round carrying invented phases would not be.
    """
    with _lock:
        current = _progress.get(case_id)
        return current.seconds() if current else {}


def read(case_id: uuid.UUID) -> dict[str, object]:
    """What to show. An unknown case is simply not running."""
    with _lock:
        current = _progress.get(case_id)
        return current.as_dict() if current else {"running": False, "steps": []}
