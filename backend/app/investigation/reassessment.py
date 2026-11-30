"""What a second round did to an issue the first round raised.

§7 states the rule negatively, and the negative is the important half: *"do not
create a disconnected new set of issues"*. A second round that raises its own
findings has not reassessed anything - it has run the same rules over more data
and produced a second list, and the auditor is left to work out which of its
entries are the ones they already looked at.

The lineage was already right here. An `AuditFlag` is the issue and survives
every round; a `FlagState` is what that issue looked like in one of them. What
was missing is the sentence between two states: *the population fell from
fifty-five to twelve, the invoices you asked for arrived and covered
forty-three of them, and these twelve are what is left*.

Everything in that sentence is counted rather than judged, and the split is
deliberate:

    the delta            records, amounts and VAT before and after - arithmetic
    the evidence         which requests were answered, and how far - Phase 3's
                         match, read back rather than re-decided
    what is still open   the references nothing received reaches
    the recommendation   which of three things the engine would do about it

What is *not* here is the part that reads like the most valuable and is the
least defensible. An alternative explanation for an anomaly - that the sixteen
uncovered invoices are intercompany, that the rate difference is a credit note
posted to the wrong period - is a hypothesis about a business, and the file
cannot settle it. §7 asks for the field and this module carries it empty, with
the reason stated, until a model is connected. An engine inventing plausible
explanations is inventing facts about a taxpayer, and rule 3 forbids exactly
that.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS
from ..domain.money import quantise
from .enums import (
    AUDITOR_ONLY_OUTCOMES,
    AuditorDecision,
    IssueOutcome,
    LifecycleTransition,
    RecommendedOutcome,
    RequestItemStatus,
    ResponseState,
)
from .models import AuditFlag, FlagDecision, FlagState, RequestItem
from .stages import PLANNING_ROUND

#: How an auditor's recorded decision lands in the outcome vocabulary. The two
#: auditor-only outcomes can be reached this way and no other.
_DECIDED: dict[AuditorDecision, IssueOutcome] = {
    AuditorDecision.CONFIRM_FINDING: IssueOutcome.CONFIRMED_FINDING,
    AuditorDecision.ACCEPT_EXPLANATION: IssueOutcome.NO_FINDING,
    # Closed by the auditor with no finding: the same outcome as accepting an
    # explanation. outcome.py already counts it as resolving the issue; leaving
    # it out here kept the issue in whatever bucket the engine last gave it.
    AuditorDecision.CLOSE_WITHOUT_FINDING: IssueOutcome.NO_FINDING,
    AuditorDecision.RESOLVE: IssueOutcome.CLEARED_ISSUE,
    AuditorDecision.NOT_APPLICABLE: IssueOutcome.CLEARED_ISSUE,
}


@dataclass(frozen=True, slots=True)
class Delta:
    """What moved between two rounds, counted rather than characterised."""

    records_before: int = 0
    records_after: int = 0
    amount_before: Decimal | None = None
    amount_after: Decimal | None = None
    vat_before: Decimal | None = None
    vat_after: Decimal | None = None

    @property
    def records_cleared(self) -> int:
        return max(self.records_before - self.records_after, 0)

    @property
    def amount_cleared(self) -> Decimal | None:
        if self.amount_before is None or self.amount_after is None:
            return None
        return quantise(self.amount_before - self.amount_after)

    @property
    def moved(self) -> bool:
        """Whether anything about the issue is different at all."""
        return self.records_before != self.records_after or self.amount_before != self.amount_after


@dataclass(frozen=True, slots=True)
class EvidenceSeen:
    """One request made about this issue, and how far the answer got."""

    kind_label: str
    response_state: ResponseState
    status: RequestItemStatus
    missing: tuple[str, ...] = ()
    reason: str = ""

    @property
    def answered(self) -> bool:
        return self.response_state is ResponseState.RECEIVED


@dataclass(slots=True)
class Reassessment:
    """One round-1 issue, seen again after the evidence came back."""

    flag_id: uuid.UUID
    flag_code: str
    title: str
    #: Where the issue stood in the round before this one. Empty when new.
    previous_status: str = ""
    transition: LifecycleTransition = LifecycleTransition.NEW
    delta: Delta = field(default_factory=Delta)
    evidence: tuple[EvidenceSeen, ...] = ()
    #: References nothing received reaches, gathered across every request.
    still_missing: tuple[str, ...] = ()
    #: The model's, once there is one. Never Python's - see the module note.
    alternative_explanations: tuple[str, ...] = ()
    recommended: RecommendedOutcome = RecommendedOutcome.MORE_EVIDENCE_REQUIRED
    outcome: IssueOutcome = IssueOutcome.OUTSTANDING_ISSUE
    #: Set when a person decided, so the screen can say the decision is theirs.
    decided_by: str = ""
    what_changed: str = ""

    @property
    def first_seen(self) -> bool:
        return self.transition is LifecycleTransition.NEW

    @property
    def settled_by_auditor(self) -> bool:
        return self.outcome in AUDITOR_ONLY_OUTCOMES


def reassess(
    flag: AuditFlag,
    current: FlagState,
    previous: FlagState | None,
    evidence: Sequence[EvidenceSeen] = (),
    decision: FlagDecision | None = None,
) -> Reassessment:
    """One issue, re-read against what the second round knows.

    The auditor's decision is applied last and outranks everything above it.
    That ordering is the whole of §8's "auditor only": the engine may work out
    that the evidence looks sufficient for an adverse conclusion, and a person
    saying otherwise ends the matter.
    """
    delta = _delta(current, previous)
    built = Reassessment(
        flag_id=flag.id,
        flag_code=flag.flag_code,
        title=flag.title,
        previous_status=previous.status.value if previous is not None else "",
        transition=current.transition,
        delta=delta,
        evidence=tuple(evidence),
        still_missing=tuple(dict.fromkeys(reference for item in evidence for reference in item.missing)),
    )
    built.what_changed = _what_changed(built)
    built.recommended = _recommend(built)
    built.outcome = _outcome(built)

    if decision is not None:
        built.outcome = _DECIDED.get(decision.decision, built.outcome)
        built.decided_by = decision.decided_by
    return built


def _delta(current: FlagState, previous: FlagState | None) -> Delta:
    if previous is None:
        return Delta(
            records_after=current.records_affected,
            amount_after=current.amount_affected,
            vat_after=current.vat_impact,
        )
    return Delta(
        records_before=previous.records_affected,
        records_after=current.records_affected,
        amount_before=previous.amount_affected,
        amount_after=current.amount_affected,
        vat_before=previous.vat_impact,
        vat_after=current.vat_impact,
    )


def _what_changed(built: Reassessment) -> str:
    """The delta as a sentence, and only what the numbers support.

    Written from the counts rather than from the transition, because the
    transition is a label and the auditor's next question is always how much.
    """
    if built.first_seen:
        return f"Raised for the first time in this round, over {built.delta.records_after} transaction(s)."

    delta = built.delta
    answered = [item for item in built.evidence if item.answered]
    parts: list[str] = []

    if not delta.moved:
        parts.append(
            f"Unchanged: still {delta.records_after} transaction(s), and nothing received has reduced it."
            if built.evidence
            else f"Unchanged: still {delta.records_after} transaction(s), and nothing was asked for."
        )
    elif delta.records_after == 0:
        parts.append(
            f"Cleared: all {delta.records_before} transaction(s) that stood in the previous round "
            f"are accounted for."
        )
    else:
        parts.append(
            f"{delta.records_cleared} of {delta.records_before} transaction(s) are accounted for; "
            f"{delta.records_after} remain."
        )
        cleared = delta.amount_cleared
        if cleared is not None and cleared != 0:
            parts.append(f"The amount under review fell by SAR {cleared:,.2f}.")

    if built.evidence:
        parts.append(
            f"{len(answered)} of {len(built.evidence)} request(s) about this issue came back in full."
        )
    if built.still_missing:
        parts.append(
            f"{len(built.still_missing)} transaction(s) the requests named are not covered by "
            f"anything received."
        )
    return " ".join(parts)


def _recommend(built: Reassessment) -> RecommendedOutcome:
    """What the engine would do, from the counts alone.

    Advice, and only ever advice. The three answers correspond to the three
    states the engine is allowed to reach, and a fourth - "this is a finding" -
    is deliberately not among them.
    """
    if built.delta.records_after == 0 and not built.first_seen:
        return RecommendedOutcome.CLEAR_ISSUE
    if built.transition is LifecycleTransition.RESOLVED:
        return RecommendedOutcome.CLEAR_ISSUE

    outstanding = [item for item in built.evidence if not item.answered]
    if outstanding or built.still_missing:
        # Something was asked for and has not fully come back. Whatever the
        # figures look like, the question put to the taxpayer is still open.
        return RecommendedOutcome.MORE_EVIDENCE_REQUIRED

    if built.evidence:
        # Everything asked about this issue came back, and the population did
        # not go away. That is the case for putting it to somebody.
        return RecommendedOutcome.PROPOSE_FINDING
    return RecommendedOutcome.MORE_EVIDENCE_REQUIRED


def _outcome(built: Reassessment) -> IssueOutcome:
    """Where the issue stands, before any auditor has touched it.

    Structurally incapable of returning the two outcomes that are the
    auditor's: they are reached in `reassess` from a recorded decision, and
    nowhere else. A test pins that, because a helpful addition here is exactly
    how an engine would quietly start confirming its own findings.
    """
    if built.recommended is RecommendedOutcome.CLEAR_ISSUE:
        return IssueOutcome.CLEARED_ISSUE
    if built.recommended is RecommendedOutcome.PROPOSE_FINDING:
        return IssueOutcome.PROPOSED_FINDING
    return IssueOutcome.OUTSTANDING_ISSUE


# ------------------------------------------------------------------- reading
async def for_round(session: AsyncSession, case_id: uuid.UUID, round_id: uuid.UUID) -> list[Reassessment]:
    """Every issue in one round, seen against the round before it."""
    states = list(
        (
            await session.execute(
                select(FlagState, AuditFlag)
                .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
                .where(FlagState.round_id == round_id, AuditFlag.case_id == case_id)
                .order_by(AuditFlag.flag_code)
            )
        ).all()
    )
    if not states:
        return []

    flag_ids = [flag.id for _, flag in states]
    prior = await _previous_states(session, flag_ids, states[0][0].round_number)
    evidence = await _evidence_by_flag(session, flag_ids)
    decisions = await _decisions(session, flag_ids)

    return [
        reassess(
            flag,
            state,
            prior.get(flag.id),
            evidence.get(flag.id, ()),
            decisions.get(flag.id),
        )
        for state, flag in states
    ]


async def _previous_states(
    session: AsyncSession, flag_ids: Sequence[uuid.UUID], round_number: int
) -> dict[uuid.UUID, FlagState]:
    """Each issue as it stood in the most recent round before this one.

    Planning included: an issue raised there and still open in Round 1 is the
    same issue, and what changed since is what the taxpayer sent in between.
    """
    if round_number <= PLANNING_ROUND:
        return {}
    rows = (
        await session.execute(
            select(FlagState)
            .where(FlagState.flag_id.in_(flag_ids), FlagState.round_number < round_number)
            .order_by(FlagState.flag_id, FlagState.round_number.desc())
        )
    ).scalars()
    latest: dict[uuid.UUID, FlagState] = {}
    for state in rows:
        latest.setdefault(state.flag_id, state)
    return latest


async def _evidence_by_flag(
    session: AsyncSession, flag_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[EvidenceSeen, ...]]:
    """What was asked about each issue, and how far the answers got.

    Read back from the match rather than recomputed. Phase 3 decided whether a
    response was responsive and complete; deciding it a second time here is how
    two answers to one question start to disagree.
    """
    rows = list(
        (await session.execute(select(RequestItem).where(RequestItem.flag_id.in_(flag_ids)))).scalars()
    )
    found: dict[uuid.UUID, list[EvidenceSeen]] = {}
    for item in rows:
        if item.flag_id is None or item.status is RequestItemStatus.WITHDRAWN:
            continue
        found.setdefault(item.flag_id, []).append(
            EvidenceSeen(
                # A question names no document kind, and there is no file to
                # fall back to naming. What the auditor sees is what was asked
                # for, so an information ask reads as one rather than borrowing
                # the label of a document nobody requested.
                kind_label=(
                    "Information requested"
                    if item.document_kind is None
                    else DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)
                ),
                response_state=ResponseState(item.response_state),
                status=item.status,
                missing=tuple(item.missing_components or ()),
                reason=item.match_reason,
            )
        )
    return {flag_id: tuple(seen) for flag_id, seen in found.items()}


async def _decisions(session: AsyncSession, flag_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, FlagDecision]:
    """The latest decision recorded against each issue, where there is one."""
    rows = (
        await session.execute(
            select(FlagDecision)
            .where(FlagDecision.flag_id.in_(flag_ids))
            .order_by(FlagDecision.flag_id, FlagDecision.decided_at.desc())
        )
    ).scalars()
    latest: dict[uuid.UUID, FlagDecision] = {}
    for decision in rows:
        latest.setdefault(decision.flag_id, decision)
    return latest
