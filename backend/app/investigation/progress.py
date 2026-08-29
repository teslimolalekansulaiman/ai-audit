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
"""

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

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class RoundProgress:
    """The steps a round has reached, oldest first."""

    running: bool = True
    steps: list[Step] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {"running": self.running, "steps": [step.as_dict() for step in self.steps]}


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
    """
    with _lock:
        current = _progress.get(case_id)
        if current is None:
            current = _progress[case_id] = RoundProgress()
        if current.steps and current.steps[-1].key == key:
            current.steps[-1] = Step(key=key, label=label, done=done, total=total)
            return
        current.steps.append(Step(key=key, label=label, done=done, total=total))


def finish(case_id: uuid.UUID) -> None:
    """Marks the round done. The steps stay, so the last poll sees the end."""
    with _lock:
        current = _progress.get(case_id)
        if current is not None:
            current.running = False


def read(case_id: uuid.UUID) -> dict[str, object]:
    """What to show. An unknown case is simply not running."""
    with _lock:
        current = _progress.get(case_id)
        return current.as_dict() if current else {"running": False, "steps": []}
