"""The lifecycle of one candidate explanation, and the gate it moves through.

A specialist never sets a state. It answers the question it was asked, in the
shape its prompt asks for, and that answer arrives here as a proposal. This
module decides whether the proposal is allowed - whether the move is legal from
where the hypothesis is, whether the person or process making it is permitted
to make it, and above all whether the thing the proposal claims happened
actually happened. Only then does the state change.

That is the whole architecture in one sentence, and it is worth being precise
about why it is built this way rather than asserted in a prompt.

**A model asked to conclude will conclude.** Given a hypothesis, evidence and a
list of states, a model returns one of the states every time - including when
nothing tested anything, because "unresolved" reads to a language model as a
failure to answer rather than as the answer. The states that mean *a test ran*
are therefore not available to it: :func:`advance` refuses SUPPORTED and
REFUTED unless it is handed a test that actually executed, and the refusal is
recorded on the hypothesis rather than discarded, so a model that keeps
proposing conclusions it has not earned is visible rather than merely blocked.

**A refusal is not a rejection of the reasoning.** An assessment that fails the
gate is still stored - see :class:`~app.investigation.models.
HypothesisAssessment` - because what the investigation considered is part of
the audit file whether or not it was acted on. What the gate withholds is the
*state change*, which is the only thing that carries weight downstream.

**Nothing here reaches a finding.** The two states an auditor alone may set are
named in ``AUDITOR_ONLY_STATES`` and enforced by the ``by_auditor`` argument,
which no model-driven path sets. CONFIRMED is where the investigation stops and
a person starts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..domain.documents import DocumentKind
from .enums import (
    AUDITOR_ONLY_STATES,
    SETTLED_STATES,
    TESTED_STATES,
    EvidenceGrade,
    HypothesisState,
    Priority,
)

#: Which moves are legal, from each state.
#:
#: Two things this shape encodes that a flat "any state to any state" would
#: not. A hypothesis cannot go straight from PROPOSED to SUPPORTED - it has to
#: pass through TESTING, because the only thing that earns SUPPORTED is a test
#: and a test has to have been started. And every tested state can go back to
#: TESTING: a later round brings documents the earlier one did not have, and a
#: question that was UNRESOLVED in round 1 is exactly the question round 2
#: exists to answer.
ALLOWED: Mapping[HypothesisState, frozenset[HypothesisState]] = {
    HypothesisState.PROPOSED: frozenset(
        {
            HypothesisState.TESTING,
            # Straight to UNRESOLVED when there is nothing to test it with at
            # all - no probe could be expressed, or the column it would need is
            # not in the file. Recorded as untested rather than as a state the
            # hypothesis never left, so it shows up as an open question.
            HypothesisState.UNRESOLVED,
            HypothesisState.CONFIRMED,
            HypothesisState.DISMISSED,
        }
    ),
    HypothesisState.TESTING: frozenset(
        {
            HypothesisState.SUPPORTED,
            HypothesisState.REFUTED,
            HypothesisState.UNRESOLVED,
            HypothesisState.CONFIRMED,
            HypothesisState.DISMISSED,
        }
    ),
    HypothesisState.SUPPORTED: frozenset(
        {HypothesisState.TESTING, HypothesisState.CONFIRMED, HypothesisState.DISMISSED}
    ),
    HypothesisState.REFUTED: frozenset(
        {HypothesisState.TESTING, HypothesisState.CONFIRMED, HypothesisState.DISMISSED}
    ),
    HypothesisState.UNRESOLVED: frozenset(
        {HypothesisState.TESTING, HypothesisState.CONFIRMED, HypothesisState.DISMISSED}
    ),
    # Settled. An auditor may change their mind - which is a decision, and goes
    # through the same gate with by_auditor set - but nothing else may.
    HypothesisState.CONFIRMED: frozenset({HypothesisState.DISMISSED, HypothesisState.TESTING}),
    HypothesisState.DISMISSED: frozenset({HypothesisState.CONFIRMED, HypothesisState.TESTING}),
}

#: The states that assert a test distinguished something. Reaching one without
#: a test that ran is the failure mode this whole module exists to prevent.
REQUIRES_A_TEST: frozenset[HypothesisState] = frozenset({HypothesisState.SUPPORTED, HypothesisState.REFUTED})


@dataclass(frozen=True, slots=True)
class Measurement:
    """What actually ran against a hypothesis, as the gate needs to see it.

    Deliberately not the tool call itself. The gate asks three questions - did
    something execute, did it come back, and does its result bear on this
    hypothesis - and a structure that answers exactly those cannot be satisfied
    by passing in something that merely looks like a result.
    """

    #: The probe or comparison that was run, by key.
    key: str
    #: True only when it executed and returned. A probe that errored is a test
    #: that did not happen, not a test that found nothing.
    ran: bool
    #: What it measured, pre-formatted. Never raw rows.
    detail: Mapping[str, str] = field(default_factory=dict)
    #: Why it did not run, when it did not.
    error: str = ""


@dataclass(frozen=True, slots=True)
class Move:
    """A proposed change of state, and everything the gate needs to judge it."""

    target: HypothesisState
    #: Why, in the words that will be shown to an auditor. A move with no
    #: stated reason is refused: a state nobody can account for is worse than
    #: no state change, because it looks like progress.
    reason: str
    #: Who is moving it. Recorded on the history entry.
    actor: str = "System"
    #: True only on a path a person drove. No model-driven caller sets this,
    #: which is what makes CONFIRMED unreachable by the engine.
    by_auditor: bool = False
    #: The tests that ran, if any.
    tests: tuple[Measurement, ...] = ()


@dataclass(frozen=True, slots=True)
class Verdict:
    """Whether the move was allowed, and what to record either way."""

    allowed: bool
    #: The state the hypothesis should now be in. Unchanged when refused.
    state: HypothesisState
    #: The sentence to store, whichever way it went.
    reason: str

    @property
    def refused(self) -> bool:
        return not self.allowed


def _tested(tests: Iterable[Measurement]) -> bool:
    return any(test.ran for test in tests)


def check(current: HypothesisState, move: Move) -> Verdict:
    """Whether this move may be made, without making it.

    Pure, and separated from :func:`advance` so the same rules can be asked
    about a move before one is proposed - the coordinator uses it to decide
    which questions are still worth asking - and so the gate itself is testable
    without a database.
    """
    if not move.reason.strip():
        return Verdict(
            False,
            current,
            "No reason was given for the change, so it was not made. A state an auditor "
            "cannot account for is worse than no state change.",
        )

    if move.target is current:
        return Verdict(False, current, f"It is already {current.value.lower()}, so nothing was changed.")

    permitted = ALLOWED.get(current, frozenset())
    if move.target not in permitted:
        return Verdict(
            False,
            current,
            f"A hypothesis that is {current.value.lower()} cannot become {move.target.value.lower()}.",
        )

    if move.target in AUDITOR_ONLY_STATES and not move.by_auditor:
        return Verdict(
            False,
            current,
            f"Only an auditor may mark a hypothesis {move.target.value.lower()}. The "
            "investigation can say what it tested and what came back; whether that is an "
            "issue is a person's decision.",
        )

    if move.target in REQUIRES_A_TEST and not _tested(move.tests):
        failed = "; ".join(test.error for test in move.tests if test.error and not test.ran)
        detail = f" The proposed test did not run: {failed}." if failed else ""
        return Verdict(
            False,
            current,
            f"Nothing measured anything, so this cannot be recorded as "
            f"{move.target.value.lower()}.{detail} It stays open as an untested question, "
            "which is what it is.",
        )

    return Verdict(True, move.target, move.reason.strip())


def advance(record: Any, move: Move, *, at: datetime | None = None) -> Verdict:
    """Applies the move to a hypothesis if the gate allows it.

    Takes the ORM row rather than importing it, so this module stays free of
    the model layer and can be exercised on anything carrying the same fields.
    The history entry is appended whichever way the verdict went - a refusal is
    part of how the investigation was conducted, and one that left no trace
    would make a model that repeatedly overreaches indistinguishable from one
    that never tried.
    """
    now = at or datetime.now(UTC)
    verdict = check(record.state, move)

    entry = {
        "at": now.isoformat(),
        "actor": move.actor,
        "from": record.state.value,
        "to": move.target.value,
        "applied": verdict.allowed,
        "reason": verdict.reason,
        "tests": [{"key": test.key, "ran": test.ran, "error": test.error} for test in move.tests],
    }
    # Reassigned rather than appended in place: JSONB columns are not tracked
    # for mutation, and a list that grows by .append() is never written back.
    record.history = [*(record.history or []), entry]
    record.updated_at = now

    if not verdict.allowed:
        return verdict

    record.state = verdict.state
    record.state_reason = verdict.reason
    if verdict.state in SETTLED_STATES:
        record.settled_at = now
        record.settled_by = move.actor
    else:
        record.settled_at = None
        record.settled_by = ""
    return verdict


# ------------------------------------------------------------------- the grade
def grade(
    *,
    tests: Iterable[Measurement],
    unexcluded_alternative: str = "",
    corroborating_documents: Iterable[DocumentKind] = (),
) -> tuple[EvidenceGrade, str]:
    """How well evidenced a hypothesis is, computed from what actually ran.

    The same ordering :mod:`app.ai.investigator` derives for an agent finding,
    lifted out so both routes to a conclusion are graded by one function rather
    than two that will drift. The judgement it encodes: an alternative the
    evidence does not exclude outranks a test that held, because a result
    consistent with two explanations has not distinguished between them.

    No model contributes to this. It is the tool-call record and the document
    list, and nothing else.
    """
    ran = [test for test in tests if test.ran]
    if not ran:
        return (
            EvidenceGrade.UNTESTED,
            "Nothing on hand could test this, so nothing here confirms or excludes it.",
        )

    if unexcluded_alternative.strip():
        return (
            EvidenceGrade.CONTESTED,
            "A test ran, but it does not distinguish this from an ordinary explanation: "
            f"{unexcluded_alternative.strip()}",
        )

    # Corroboration means evidence from outside the platform's own parse of the
    # taxpayer's books. The registers agreeing with themselves is not
    # independent of the possibility that the registers are what is wrong.
    outside = sorted(
        {
            kind.value.replace("_", " ").lower()
            for kind in corroborating_documents
            if kind not in _SELF_REPORTED
        }
    )
    if outside:
        return (
            EvidenceGrade.CORROBORATED,
            f"The test held, and the case holds evidence beyond the registers themselves "
            f"({', '.join(outside)}).",
        )
    return (
        EvidenceGrade.SUPPORTED,
        "The test held on the registers and return. No document outside them was available "
        "to corroborate it.",
    )


#: The taxpayer's own account of itself. Agreement among these is consistency,
#: not corroboration.
#:
#: Every listing the taxpayer can file beside the two registers belongs here,
#: and the set was short of them. A second spreadsheet from the same party is
#: the same party: holding an export listing, an import listing or a listing of
#: exempt purchases lifted a finding from SUPPORTED to CORROBORATED and said
#: "the case holds evidence beyond the registers themselves", which was not
#: true of any of them. Rule 3 puts grading in Python so a model cannot inflate
#: it; a registry short an entry inflates it just as effectively - and it was
#: short again the day the reverse-charge listing arrived, which is why the
#: test now derives this set from the register datasets rather than listing it
#: a second time.
_SELF_REPORTED: frozenset[DocumentKind] = frozenset(
    {
        DocumentKind.SALES_REGISTER,
        DocumentKind.PURCHASE_REGISTER,
        DocumentKind.VAT_RETURN,
        DocumentKind.TAXPAYER_IMPORTS,
        DocumentKind.TAXPAYER_EXPORTS,
        DocumentKind.EXEMPT_PURCHASES,
        DocumentKind.REVERSE_CHARGE_PURCHASES,
    }
)


# ---------------------------------------------------------------- prioritising
def prioritise(
    *,
    state: HypothesisState,
    grade_: EvidenceGrade | None,
    amount_at_stake: Any = None,
    would_settle_it: Iterable[str] = (),
) -> tuple[Priority, str]:
    """Which questions are worth the auditor's time first, and why.

    A priority and a stated reason rather than a score. Rule 3 forbids a model
    producing a confidence number because an auditor cannot argue with one;
    the same objection applies to the engine producing a ranking figure, so
    this returns a band an auditor can disagree with and the sentence that
    would let them.

    The ordering is about what a person can act on, not about how likely the
    hypothesis is to be true. Something tested and standing, with money against
    it, is a decision waiting to be made. Something nothing could test, where
    naming the missing document would settle it, is an ask waiting to be sent.
    Those are both urgent, for opposite reasons.
    """
    settles = [item for item in would_settle_it if str(item).strip()]
    money = _positive(amount_at_stake)

    if state is HypothesisState.SUPPORTED and money:
        return (
            Priority.HIGH,
            "A test ran and the evidence is consistent with it, and there is VAT against it. "
            "This is a decision waiting to be made.",
        )
    if state is HypothesisState.SUPPORTED:
        return (
            Priority.MEDIUM,
            "A test ran and the evidence is consistent with it, but no VAT impact could be "
            "calculated from what is held.",
        )
    if state is HypothesisState.UNRESOLVED and settles:
        return (
            Priority.HIGH,
            "Nothing on hand could test this, and the document that would settle it is named. "
            "This is an ask waiting to be sent.",
        )
    if state is HypothesisState.UNRESOLVED:
        return (
            Priority.MEDIUM,
            "Nothing on hand could test this, and nothing identified what would. It stays open.",
        )
    if grade_ is EvidenceGrade.CONTESTED:
        return (
            Priority.MEDIUM,
            "The challenge produced an ordinary explanation the evidence does not exclude. "
            "Worth reading before it is either pursued or dropped.",
        )
    if state is HypothesisState.REFUTED:
        return (
            Priority.LOW,
            "A test ran and the evidence contradicts it. Kept because what was ruled out is "
            "part of the file, not because it needs work.",
        )
    return (Priority.LOW, "Nothing has been asked of this yet.")


def _positive(value: Any) -> bool:
    try:
        return value is not None and float(value) > 0
    except (TypeError, ValueError):
        return False


__all__ = [
    "ALLOWED",
    "REQUIRES_A_TEST",
    "Move",
    "Measurement",
    "Verdict",
    "advance",
    "check",
    "grade",
    "prioritise",
    "TESTED_STATES",
]
