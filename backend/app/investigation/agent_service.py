"""Reading and running the investigative agent from the workspace.

Kept apart from :mod:`app.investigation.service` because the boundary matters:
everything in there is measured, and everything the agent produces is read. A
single module holding both would make the two look interchangeable to whoever
edits it next, which is the mistake this whole design is arranged to prevent.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import context as case_context
from ..ai import investigator
from ..ai.regulation import RegulationSource, is_configured, null_source
from ..llm import LLMService
from . import schemas as S
from .enums import EventType
from .models import AgentFinding, AgentRun, InvestigationRound
from .stages import NOTHING_IN_PLANNING, PLANNING_ROUND


async def latest_run(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> AgentRun | None:
    query = select(AgentRun).where(AgentRun.case_id == case_id)
    if round_number is not None:
        query = query.where(AgentRun.round_number == round_number)
    return (await session.execute(query.order_by(AgentRun.started_at.desc()).limit(1))).scalars().first()


async def view(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_number: int | None,
    *,
    llm: LLMService | None = None,
) -> S.InvestigatorView:
    """The panel: the latest run, its findings, and what is still unexamined."""
    run = await latest_run(session, case_id, round_number)
    snapshot = await case_context.build(session, case_id, round_number=round_number)
    open_anomalies = len(snapshot.anomalies()) if snapshot else 0

    unavailable = None
    if snapshot is None or snapshot.round is None:
        unavailable = "Run an investigation round first - there is nothing measured to investigate yet."
    elif open_anomalies == 0 and snapshot.round.round_number == PLANNING_ROUND:
        unavailable = NOTHING_IN_PLANNING
    elif open_anomalies == 0:
        unavailable = "Nothing in this round fell outside its expected band, so there is nothing to explain."

    return S.InvestigatorView(
        run=_run_out(run) if run is not None else None,
        anomalies_open=open_anomalies,
        unavailable_reason=unavailable,
    )


async def investigate(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_number: int | None,
    llm: LLMService,
    *,
    regulation: RegulationSource | None = None,
    actor: str = "Auditor",
) -> tuple[S.AgentRunOut | None, str | None]:
    """Runs the pipeline over a round. Returns the run, or why it could not."""
    snapshot = await case_context.build(session, case_id, round_number=round_number)
    if snapshot is None or snapshot.round is None:
        return None, "There is no completed round to investigate."

    round_ = await session.get(InvestigationRound, snapshot.round.round_id)
    if round_ is None:
        return None, "There is no completed round to investigate."

    outcome = await investigator.run(
        session,
        case_id=case_id,
        round_=round_,
        context=snapshot,
        llm=llm,
        regulation=regulation or null_source(),
        actor=actor,
    )

    from .service import record_event

    await record_event(
        session,
        case_id=case_id,
        round_number=round_.round_number,
        event_type=EventType.INVESTIGATION_RUN,
        title=(
            f"Investigation produced {len(outcome.findings)} finding(s)"
            if outcome.run.status.value == "COMPLETED"
            else "Investigation could not run"
        ),
        detail={
            "status": outcome.run.status.value,
            "anomalies_considered": outcome.run.anomalies_considered,
            "clusters": outcome.run.clusters,
            "findings": len(outcome.findings),
            "stand_in": outcome.run.stand_in,
        },
        actor=actor,
    )
    await session.flush()
    return _run_out(outcome.run, outcome.findings), outcome.run.error


async def dismiss(
    session: AsyncSession, finding_id: uuid.UUID, payload: S.AgentFindingUpdate
) -> AgentFinding | None:
    """Sets an agent finding aside, or restores it. Never deletes it.

    Kept rather than removed: what the investigation looked at and what the
    auditor rejected is part of the audit file, and a panel that quietly loses
    its rejects cannot be reviewed later.
    """
    finding = await session.get(AgentFinding, finding_id)
    if finding is None:
        return None
    if payload.dismissed:
        finding.dismissed_at = datetime.now(UTC)
        finding.dismissed_by = payload.dismissed_by or "Auditor"
    else:
        finding.dismissed_at = None
        finding.dismissed_by = ""
    await session.flush()
    return finding


def describe_source(source: RegulationSource) -> str:
    return source.describe() if not is_configured(source) else f"{source.describe()} (configured)"


def _finding_out(finding: AgentFinding) -> S.AgentFindingOut:
    return S.AgentFindingOut(
        id=finding.id,
        round_number=finding.round_number,
        title=finding.title,
        statement=finding.statement,
        cluster=finding.cluster,
        anomaly_refs=list(finding.anomaly_refs or []),
        hypothesis=finding.hypothesis,
        predictions=[S.AgentPrediction(**entry) for entry in (finding.predictions or [])],
        supporting=list(finding.supporting or []),
        contradicting=list(finding.contradicting or []),
        alternative_explanation=finding.alternative_explanation,
        evidence_grade=finding.evidence_grade.value,
        grade_reason=finding.grade_reason,
        missing_evidence=list(finding.missing_evidence or []),
        regulatory_basis=finding.regulatory_basis,
        recommended_action=finding.recommended_action,
        challenged=finding.challenged,
        dismissed=finding.dismissed_at is not None,
        dismissed_by=finding.dismissed_by,
        created_at=finding.created_at,
    )


def _run_out(run: AgentRun, findings: list[AgentFinding] | None = None) -> S.AgentRunOut:
    """The run as the panel sees it.

    ``findings`` is passed explicitly straight after a run, where the records
    are still pending and the relationship would have to go back to the
    database to discover rows it has not written yet.
    """
    return S.AgentRunOut(
        id=run.id,
        round_number=run.round_number,
        status=run.status.value,
        model=run.model,
        adapter=run.adapter,
        prompt_versions=dict(run.prompt_versions or {}),
        anomalies_considered=run.anomalies_considered,
        clusters=run.clusters,
        hypotheses=run.hypotheses,
        tool_calls=list(run.tool_calls or []),
        guard_report=dict(run.guard_report or {}),
        stand_in=run.stand_in,
        error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
        findings=[_finding_out(finding) for finding in (run.findings if findings is None else findings)],
    )
