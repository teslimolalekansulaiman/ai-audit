"""What the Findings register's buttons do.

Each button writes the record its item already has, through the service that
already writes it - so a decision taken on the register is the same decision as
one taken on the Analysis screen that owns the item, and the two screens cannot
disagree about it:

- an issue is decided with the issue decisions (:func:`service.record_decision`);
- an observation is settled through the investigation's own lifecycle, which is
  the only route to CONFIRMED and refuses a move it does not allow;
- a rulebook cause is confirmed as a finding naming it, or its exceptions are
  accepted with the reason (the disposition the sign-off gate already reads);
- a platform check, a comparison, a probe and an agent's finding are confirmed
  as a finding naming the item as the check it came from, and set aside with a
  :class:`~app.investigation.models.RegisterDecision`.

**Nothing here decides anything.** Every call is an auditor's, with the reason
they gave. Figures on a finding are copied from what the item measured and stay
editable on the finding.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import hypothesis_service, service
from . import register_causes as C
from . import schemas as S
from .enums import AuditorDecision, ExceptionStatus, FindingStatus, HypothesisState
from .findings_page import TAX, _reads_as
from .models import (
    AgentFinding,
    CaseProbe,
    Finding,
    InvestigationRound,
    ProbeResult,
    RegisterDecision,
    RuleResult,
)
from .register import Action


class NotDecidable(ValueError):
    """The button asked for something the item's own lifecycle refuses, or names nothing."""


DEFAULT_CONFIRMATION = "Confirmed from the Findings register."


async def decide(
    session: AsyncSession,
    case_id: uuid.UUID,
    part_key: str,
    action: str,
    reason: str,
    actor: str,
) -> str:
    """Records one decision on one part of a register item. Returns what was recorded."""
    try:
        chosen = Action(action)
    except ValueError as error:
        raise NotDecidable(f"{action!r} is not one of {', '.join(a.value for a in Action)}.") from error
    reason = (reason or "").strip()
    if chosen is Action.NOT_A_FINDING and not reason:
        raise NotDecidable(
            "Say why it is not a finding. A decision with no reason is not one anybody can stand behind."
        )
    head, _, rest = part_key.partition(":")
    if not rest:
        raise NotDecidable(f"{part_key!r} names no item.")

    if head == "issue":
        return await _issue(session, case_id, uuid.UUID(rest), chosen, reason, actor)
    if head == "observation":
        return await _observation(session, case_id, uuid.UUID(rest), chosen, reason, actor)
    if head == "rulebook":
        rule_id, _, digest = rest.rpartition(":")
        return await _rulebook(session, case_id, rule_id, digest, chosen, reason, actor)
    if head == "check":
        return await _check(session, case_id, rest, chosen, reason, actor)
    if head == "difference":
        return await _difference(session, case_id, rest, chosen, reason, actor)
    if head == "probe":
        return await _probe(session, case_id, rest, chosen, reason, actor)
    if head == "agent":
        return await _agent(session, case_id, uuid.UUID(rest), chosen, reason, actor)
    raise NotDecidable(f"A {head!r} is decided where it is shown, not from the register.")


# ------------------------------------------------------------------ issues
async def _issue(session, case_id, flag_id, chosen, reason, actor) -> str:
    if chosen is Action.REOPEN:
        decision = AuditorDecision.KEEP_UNDER_REVIEW
    elif chosen is Action.CONFIRM:
        decision = AuditorDecision.CONFIRM_FINDING
    else:
        decision = AuditorDecision.ACCEPT_EXPLANATION
    latest = await service.resolve_round(session, case_id, None)
    recorded = await service.record_decision(
        session,
        case_id,
        flag_id,
        S.DecisionBody(
            decision=decision,
            rationale=reason
            or ("Reopened from the Findings register." if chosen is Action.REOPEN else DEFAULT_CONFIRMATION),
            decided_by=actor,
        ),
        latest.round_number if latest else 1,
    )
    if recorded is None:
        raise NotDecidable("That issue is not on this case.")
    return decision.value


# ------------------------------------------------------------ observations
async def _observation(session, case_id, hypothesis_id, chosen, reason, actor) -> str:
    if chosen is Action.REOPEN:
        raise NotDecidable("A settled observation stays settled; it is the record of what was concluded.")
    state = HypothesisState.CONFIRMED if chosen is Action.CONFIRM else HypothesisState.DISMISSED
    record, why = await hypothesis_service.decide(
        session,
        case_id,
        hypothesis_id,
        S.HypothesisDecisionBody(state=state, reason=reason or DEFAULT_CONFIRMATION, actor=actor),
    )
    if record is None:
        raise NotDecidable(why or "That observation is not on this case.")
    if record.state is not state:
        raise NotDecidable(why)
    return state.value


# -------------------------------------------------------------- the rulebook
async def _rulebook(session, case_id, rule_id, digest, chosen, reason, actor) -> str:
    log = await service.exception_log(session, case_id, phase=None, rerun=False)
    issue = next(
        (i for i in log.issues if i.rule_id == rule_id and C.digest(i.key) == digest),
        None,
    )
    if issue is None:
        raise NotDecidable(f"No {rule_id} cause like that is on the log any more. Refresh and try again.")
    if chosen is Action.CONFIRM:
        _, measures = _reads_as(rule_id)
        return await _confirm(
            session,
            case_id,
            check_code=C.spec_cause(rule_id, issue.key),
            title=issue.headline or issue.fault or issue.description,
            statement=issue.example or issue.description,
            amount=issue.exposure,
            vat=issue.exposure if measures == TAX else None,
            reason=reason,
            actor=actor,
            evidence=list(issue.references[:20]),
        )
    status = ExceptionStatus.OPEN if chosen is Action.REOPEN else ExceptionStatus.ACCEPTED
    for member in issue.member_ids:
        await service.decide_exception(
            session,
            case_id,
            member,
            S.ExceptionUpdate(
                status=status, owner=actor, note=reason or "Reopened from the Findings register."
            ),
            actor=actor,
        )
    return status.value


# ---------------------------------------------------- checks and comparisons
async def _check(session, case_id, code, chosen, reason, actor) -> str:
    cause = C.rule_cause(code)
    if chosen is not Action.CONFIRM:
        return await _set_aside(session, case_id, cause, chosen, reason, actor)
    result = await session.scalar(
        select(RuleResult)
        .join(InvestigationRound, InvestigationRound.id == RuleResult.round_id)
        .where(InvestigationRound.case_id == case_id, RuleResult.rule_code == code)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    if result is None:
        raise NotDecidable(f"{code} has not run on this case.")
    return await _confirm(
        session,
        case_id,
        check_code=code,
        title=result.rule_name,
        statement=result.summary,
        amount=result.amount_affected,
        vat=result.vat_impact,
        reason=reason,
        actor=actor,
        category=result.category,
    )


async def _difference(session, case_id, kind, chosen, reason, actor) -> str:
    cause = C.reconciliation_cause(kind)
    if chosen is not Action.CONFIRM:
        return await _set_aside(session, case_id, cause, chosen, reason, actor)
    view = await service.reconciliation_view(session, case_id, None)
    recon = next((r for r in view.reconciliations if str(r.kind) == kind), None)
    if recon is None:
        raise NotDecidable(f"No {kind} comparison is on this case.")
    residual = recon.unexplained
    if residual is None and recon.declared is not None and recon.reconstructed is not None:
        residual = recon.reconstructed - recon.declared
    return await _confirm(
        session,
        case_id,
        check_code=cause,
        title=recon.label,
        statement=(
            f"{recon.declared_source or 'Declared'}: {recon.declared}; "
            f"{recon.reconstructed_source or 'Rebuilt from the file'}: {recon.reconstructed}; "
            f"difference {residual}."
        ),
        amount=residual,
        vat=residual if recon.measures == TAX else None,
        reason=reason,
        actor=actor,
    )


async def _probe(session, case_id, key, chosen, reason, actor) -> str:
    cause = f"{C.PROBE}:{key}"
    if chosen is not Action.CONFIRM:
        return await _set_aside(session, case_id, cause, chosen, reason, actor)
    row = (
        await session.execute(
            select(ProbeResult, CaseProbe)
            .join(CaseProbe, CaseProbe.id == ProbeResult.probe_id)
            .where(CaseProbe.case_id == case_id, CaseProbe.key == key)
            .order_by(ProbeResult.created_at.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        raise NotDecidable(f"No measurement called {key!r} has run on this case.")
    result, probe = row
    return await _confirm(
        session,
        case_id,
        check_code=cause,
        title=probe.title,
        statement=result.summary,
        amount=result.amount_matched,
        vat=None,
        reason=reason,
        actor=actor,
    )


async def _agent(session, case_id, finding_id, chosen, reason, actor) -> str:
    found = await session.get(AgentFinding, finding_id)
    if found is None or found.case_id != case_id:
        raise NotDecidable("That agent finding is not on this case.")
    if chosen is Action.CONFIRM:
        return await _confirm(
            session,
            case_id,
            check_code=f"{C.AGENT}:{found.id}",
            title=found.title,
            statement=found.statement,
            amount=None,
            vat=None,
            reason=reason,
            actor=actor,
        )
    if chosen is Action.REOPEN:
        found.dismissed_at = None
        found.dismissed_by = ""
        return "REOPENED"
    found.dismissed_at = datetime.now(UTC)
    found.dismissed_by = actor
    return "DISMISSED"


# ----------------------------------------------------------------- records
async def _set_aside(session, case_id, cause, chosen, reason, actor) -> str:
    if chosen is Action.REOPEN:
        await session.execute(
            delete(RegisterDecision).where(
                RegisterDecision.case_id == case_id, RegisterDecision.item_key == cause
            )
        )
        return "REOPENED"
    held = await session.scalar(
        select(RegisterDecision).where(
            RegisterDecision.case_id == case_id, RegisterDecision.item_key == cause
        )
    )
    if held is None:
        session.add(
            RegisterDecision(
                case_id=case_id, item_key=cause, decision="NOT_A_FINDING", reason=reason, actor=actor
            )
        )
    else:
        held.reason, held.actor, held.decided_at = reason, actor, datetime.now(UTC)
    await session.flush()
    return "NOT_A_FINDING"


async def _confirm(
    session,
    case_id,
    *,
    check_code: str,
    title: str,
    statement: str,
    amount,
    vat,
    reason: str,
    actor: str,
    category=None,
    evidence: list[str] | None = None,
) -> str:
    """Writes the finding, once. A second press finds the first and confirms it."""
    existing = await session.scalar(
        select(Finding).where(Finding.case_id == case_id, Finding.source_check == check_code[:64])
    )
    if existing is not None:
        existing.status = FindingStatus.CONFIRMED
        await session.flush()
        return "CONFIRMED"
    try:
        await service.create_finding(
            session,
            case_id,
            S.FindingCreate(
                title=(title or check_code)[:300],
                statement=statement or title or check_code,
                status=FindingStatus.CONFIRMED,
                category=category,
                rationale=reason or DEFAULT_CONFIRMATION,
                amount=amount,
                vat_impact=vat,
                check_code=check_code[:64],
                supporting_evidence=evidence or [],
                created_by=actor,
            ),
        )
    except service.NothingToConfirm as error:
        raise NotDecidable(str(error)) from error
    return "CONFIRMED"


__all__ = ["DEFAULT_CONFIRMATION", "NotDecidable", "decide"]
