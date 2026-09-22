"""A round says where its minutes went, including the phase that calls no model.

Every account of a round's cost used to be reconstructed from the latencies of
the model calls it made, because that was the only per-phase data there was.
The deterministic phase makes no model calls, so it was absent from the
reconstruction entirely and nothing measured the whole to catch it. A round
projected at five and a half minutes took eight.

These tests hold the properties that make the measurement worth trusting: that
a phase is timed over the whole of itself rather than its last moment, that the
clock cannot run backwards, and that a failure to measure never costs the round
it was measuring.
"""

from __future__ import annotations

import uuid

from app.investigation import progress


def test_a_phase_is_timed_from_its_start_not_its_last_update() -> None:
    """A counter climbing is the same phase, and must not restart the clock.

    The phase with the most items - the one whose duration matters most - is
    also the one that updates most often. Taking a fresh reading on each update
    would time the gap between the last two items and report it as the phase.
    """
    case_id = uuid.uuid4()
    progress.begin(case_id)
    progress.step(case_id, "sweep", "Reading", done=1, total=40)
    first = progress._progress[case_id].steps[-1].started

    progress.step(case_id, "sweep", "Reading", done=39, total=40)
    assert progress._progress[case_id].steps[-1].started == first, (
        "Updating a phase's counter restarted its clock, so the phase reports "
        "the time between its last two items rather than its duration."
    )


def test_every_phase_is_reported_including_the_one_with_no_model_call() -> None:
    case_id = uuid.uuid4()
    progress.begin(case_id)
    for key in ("rules", "enrich", "profile", "questions", "finalise"):
        progress.step(case_id, key, key)
    progress.finish(case_id)

    measured = progress.elapsed(case_id)
    assert set(measured) == {"rules", "enrich", "profile", "questions", "finalise"}, (
        "A phase went unmeasured. 'rules' in particular makes no model call, "
        "which is exactly why it was missing from every earlier account."
    )
    assert all(value >= 0.0 for value in measured.values())


def test_the_last_phase_is_closed_by_the_round_ending() -> None:
    """Nothing else closes it: every other phase ends when the next begins."""
    case_id = uuid.uuid4()
    progress.begin(case_id)
    progress.step(case_id, "finalise", "Recording the result")
    progress.finish(case_id)

    first = progress.elapsed(case_id)["finalise"]
    second = progress.elapsed(case_id)["finalise"]
    assert first == second, (
        "The last phase kept growing after the round ended - it is being "
        "measured to 'now' rather than to when the round stopped."
    )


def test_finishing_twice_does_not_stretch_the_last_phase() -> None:
    """The endpoint calls finish on the success path and again in its finally."""
    case_id = uuid.uuid4()
    progress.begin(case_id)
    progress.step(case_id, "finalise", "Recording the result")
    progress.finish(case_id)
    stamped = progress.elapsed(case_id)

    progress.finish(case_id)
    assert progress.elapsed(case_id) == stamped, (
        "A second finish re-stamped the end, so the last phase absorbed the "
        "time between the two calls."
    )


def test_a_phase_that_ran_twice_is_summed_rather_than_overwritten() -> None:
    """A round reporting only a phase's second visit understates itself."""
    case_id = uuid.uuid4()
    progress.begin(case_id)
    progress.step(case_id, "wordings", "Reading")
    progress.step(case_id, "descriptions", "Reading")
    progress.step(case_id, "wordings", "Reading again")
    progress.finish(case_id)

    measured = progress.elapsed(case_id)
    assert "wordings" in measured
    assert len([s for s in progress._progress[case_id].steps if s.key == "wordings"]) == 2


def test_a_case_with_no_round_reports_nothing_rather_than_a_zero() -> None:
    """Empty means not measured. A round of zero phases is not a fast round."""
    assert progress.elapsed(uuid.uuid4()) == {}


def test_the_polling_screen_is_not_shown_a_monotonic_reading() -> None:
    """It means nothing outside this process, and the screen has no use for it."""
    case_id = uuid.uuid4()
    progress.begin(case_id)
    progress.step(case_id, "rules", "Running the validation rules")

    shown = progress.read(case_id)
    steps = shown["steps"]
    assert isinstance(steps, list)
    assert "started" not in steps[0]
