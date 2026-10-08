"""The gate a hypothesis moves through.

The properties here are the ones that have to hold no matter what a model
returns, because the model is the part no test can pin down. Every one of them
is a refusal: what the engine is *not* allowed to do with a question, however
confidently it asks to.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.domain.documents import DocumentKind
from app.investigation.enums import EvidenceGrade, HypothesisState, Priority, SignalOrigin
from app.investigation.hypothesis import (
    ALLOWED,
    Measurement,
    Move,
    advance,
    check,
    grade,
    prioritise,
)


def _row(state: HypothesisState = HypothesisState.PROPOSED) -> SimpleNamespace:
    """A stand-in for the ORM row, carrying only what the gate touches."""
    return SimpleNamespace(
        state=state,
        state_reason="",
        history=[],
        updated_at=None,
        settled_at=None,
        settled_by="",
    )


def _ran(key: str = "probe-1") -> tuple[Measurement, ...]:
    return (Measurement(key=key, ran=True, detail={"count": "12"}),)


def _failed(error: str = "the column is not in the file") -> tuple[Measurement, ...]:
    return (Measurement(key="probe-1", ran=False, error=error),)


# ------------------------------------------------- what the engine may not do
def test_supported_needs_a_test_that_actually_ran():
    """The failure this whole module exists to prevent.

    A model handed a hypothesis and a list of states will pick one. SUPPORTED
    has to be earned by a measurement, and a measurement that errored is not a
    measurement that found nothing.
    """
    verdict = check(HypothesisState.TESTING, Move(HypothesisState.SUPPORTED, "it holds"))
    assert verdict.refused
    assert "Nothing measured anything" in verdict.reason


def test_refuted_needs_a_test_too():
    """Symmetric, and not obviously so.

    Refuting is as much a claim about evidence as supporting is, and a model
    that cannot reach SUPPORTED will otherwise reach REFUTED instead - which
    quietly closes a real question and looks like diligence.
    """
    verdict = check(HypothesisState.TESTING, Move(HypothesisState.REFUTED, "contradicted"))
    assert verdict.refused


def test_a_failed_test_says_why_it_could_not_conclude():
    verdict = check(
        HypothesisState.TESTING,
        Move(HypothesisState.SUPPORTED, "it holds", tests=_failed("no treatment column")),
    )
    assert verdict.refused
    assert "no treatment column" in verdict.reason


def test_confirmed_is_closed_to_the_engine():
    """CONFIRMED is where the investigation stops and a person starts."""
    verdict = check(
        HypothesisState.TESTING,
        Move(HypothesisState.CONFIRMED, "clearly an issue", tests=_ran()),
    )
    assert verdict.refused
    assert "Only an auditor" in verdict.reason


def test_dismissed_is_closed_to_the_engine():
    verdict = check(HypothesisState.TESTING, Move(HypothesisState.DISMISSED, "nothing here"))
    assert verdict.refused
    assert "Only an auditor" in verdict.reason


def test_an_auditor_may_confirm_without_any_test_at_all():
    """The auditor is authoritative, and often knows something the file does not.

    A gate that required a passing probe before a person could record what they
    had established by other means would push them to fabricate one.
    """
    verdict = check(
        HypothesisState.UNRESOLVED,
        Move(HypothesisState.CONFIRMED, "confirmed against the invoice file", by_auditor=True),
    )
    assert verdict.allowed


def test_a_move_with_no_reason_is_refused():
    verdict = check(
        HypothesisState.TESTING,
        Move(HypothesisState.SUPPORTED, "   ", tests=_ran()),
    )
    assert verdict.refused
    assert "No reason was given" in verdict.reason


def test_proposed_cannot_jump_straight_to_supported():
    """Only a test earns SUPPORTED, and a test has to have been started."""
    verdict = check(
        HypothesisState.PROPOSED,
        Move(HypothesisState.SUPPORTED, "it holds", tests=_ran()),
    )
    assert verdict.refused
    assert "cannot become" in verdict.reason


def test_proposed_may_go_straight_to_unresolved():
    """Nothing could test it, and that is a state rather than a silence."""
    verdict = check(
        HypothesisState.PROPOSED,
        Move(HypothesisState.UNRESOLVED, "no probe could be expressed for this"),
    )
    assert verdict.allowed


def test_a_tested_hypothesis_can_be_reopened_by_a_later_round():
    """Round 2 exists to answer what round 1 could not."""
    for settled in (HypothesisState.SUPPORTED, HypothesisState.REFUTED, HypothesisState.UNRESOLVED):
        assert HypothesisState.TESTING in ALLOWED[settled]


def test_every_state_can_be_left():
    """A state with no exit is a hypothesis nobody can ever finish working."""
    for state in HypothesisState:
        assert ALLOWED.get(state), state


# ----------------------------------------------------------- what gets recorded
def test_a_refusal_is_written_to_the_history():
    """A blocked overreach that left no trace is indistinguishable from restraint."""
    record = _row(HypothesisState.TESTING)
    verdict = advance(record, Move(HypothesisState.SUPPORTED, "it holds"))

    assert verdict.refused
    assert record.state is HypothesisState.TESTING
    assert len(record.history) == 1
    assert record.history[0]["applied"] is False
    assert record.history[0]["to"] == "SUPPORTED"


def test_history_is_reassigned_not_appended_in_place():
    """JSONB is not mutation-tracked; a list grown by append never gets written."""
    record = _row(HypothesisState.PROPOSED)
    original = record.history
    advance(record, Move(HypothesisState.TESTING, "running the probe"))
    assert record.history is not original
    assert len(record.history) == 1


def test_an_allowed_move_changes_the_state_and_states_why():
    record = _row(HypothesisState.TESTING)
    verdict = advance(record, Move(HypothesisState.SUPPORTED, "the register agrees", tests=_ran()))

    assert verdict.allowed
    assert record.state is HypothesisState.SUPPORTED
    assert record.state_reason == "the register agrees"
    assert record.history[-1]["applied"] is True


def test_settling_records_who_and_when_and_reopening_clears_it():
    record = _row(HypothesisState.UNRESOLVED)
    at = datetime(2026, 3, 1, tzinfo=UTC)
    advance(
        record,
        Move(HypothesisState.CONFIRMED, "confirmed", actor="A. Auditor", by_auditor=True),
        at=at,
    )
    assert record.settled_at == at
    assert record.settled_by == "A. Auditor"

    advance(record, Move(HypothesisState.TESTING, "new documents arrived", actor="System"))
    assert record.settled_at is None
    assert record.settled_by == ""


def test_the_same_state_twice_is_refused_rather_than_recorded_as_progress():
    record = _row(HypothesisState.TESTING)
    verdict = advance(record, Move(HypothesisState.TESTING, "still testing"))
    assert verdict.refused
    assert "already testing" in verdict.reason


# ------------------------------------------------------------------- the grade
def test_nothing_that_ran_is_untested_not_weak():
    level, reason = grade(tests=_failed())
    assert level is EvidenceGrade.UNTESTED
    assert "Nothing on hand could test this" in reason


def test_an_unexcluded_alternative_outranks_a_passing_test():
    """A result consistent with two explanations has not distinguished them."""
    level, _ = grade(
        tests=_ran(),
        unexcluded_alternative="the supplier bills in advance",
        corroborating_documents=(DocumentKind.BANK_STATEMENT,),
    )
    assert level is EvidenceGrade.CONTESTED


def test_the_registers_agreeing_with_themselves_is_not_corroboration():
    level, reason = grade(
        tests=_ran(),
        corroborating_documents=(DocumentKind.SALES_REGISTER, DocumentKind.VAT_RETURN),
    )
    assert level is EvidenceGrade.SUPPORTED
    assert "No document outside them" in reason


def test_a_document_outside_the_registers_corroborates():
    level, reason = grade(tests=_ran(), corroborating_documents=(DocumentKind.BANK_STATEMENT,))
    assert level is EvidenceGrade.CORROBORATED
    assert "bank statement" in reason


def test_every_register_the_taxpayer_files_is_their_own_account():
    """A listing the taxpayer wrote cannot corroborate a register the taxpayer wrote.

    Derived from the register datasets rather than restated: the set was short
    an entry twice, each time a new listing box was added, and each time a
    second spreadsheet from the same party graded a finding CORROBORATED.
    """
    from app.investigation.enums import REGISTER_DATASETS
    from app.investigation.hypothesis import _SELF_REPORTED
    from app.rules.recon_runner import _DOCUMENT_FOR

    own_account = {_DOCUMENT_FOR[kind] for kind in REGISTER_DATASETS} | {DocumentKind.VAT_RETURN}
    assert own_account <= _SELF_REPORTED
    for kind in own_account:
        level, _ = grade(tests=_ran(), corroborating_documents=(kind,))
        assert level is EvidenceGrade.SUPPORTED, kind


# -------------------------------------------------------------------- priority
def test_an_unresolved_question_with_a_named_document_is_an_ask_waiting_to_be_sent():
    level, reason = prioritise(
        state=HypothesisState.UNRESOLVED,
        grade_=EvidenceGrade.UNTESTED,
        would_settle_it=["PURCHASE_INVOICE"],
    )
    assert level is Priority.HIGH
    assert "ask waiting to be sent" in reason


def test_a_supported_hypothesis_with_money_against_it_is_a_decision_waiting():
    level, reason = prioritise(
        state=HypothesisState.SUPPORTED, grade_=EvidenceGrade.SUPPORTED, amount_at_stake=45_000
    )
    assert level is Priority.HIGH
    assert "decision waiting to be made" in reason


def test_priority_is_a_band_with_a_reason_never_a_score():
    """Rule 3 applied to the engine as well as to the model.

    A ranking number an auditor cannot argue with is the same fake precision as
    a model's confidence rating, whichever side of the boundary produces it.
    """
    for state in HypothesisState:
        level, reason = prioritise(state=state, grade_=None)
        assert isinstance(level, Priority)
        assert reason.strip()


def test_a_refuted_hypothesis_is_kept_but_not_urgent():
    level, reason = prioritise(state=HypothesisState.REFUTED, grade_=EvidenceGrade.SUPPORTED)
    assert level is Priority.LOW
    assert "part of the file" in reason


# -------------------------------------------------------------- the signal side
def test_two_origins_need_no_model():
    """A rule firing and two documents disagreeing are both arithmetic.

    Named as a set rather than left implicit so the investigation can say which
    of its questions stand up with no model configured at all.
    """
    from app.investigation.enums import MEASURED_ORIGINS

    assert SignalOrigin.DETERMINISTIC_EXCEPTION in MEASURED_ORIGINS
    assert SignalOrigin.CROSS_DOCUMENT_OBSERVATION in MEASURED_ORIGINS
    assert SignalOrigin.AUDITOR_RAISED not in MEASURED_ORIGINS


@pytest.mark.parametrize("origin", list(SignalOrigin))
def test_every_origin_is_recordable(origin):
    assert origin.value.isupper()
