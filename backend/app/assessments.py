"""AI-produced assessments attached to a case.

Composes the audit agents with persistence. Contains no model, provider or
platform knowledge - it asks :class:`~app.llm.service.LLMService` for whichever
model is configured and records what answered, so a finding stays attributable
after the configuration moves on.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .ai import AuditReportAgent, DocumentAnalysisAgent, VatInvestigationAgent
from .domain.gastat import activity_label
from .domain.status import AssessmentKind
from .llm import LLMService
from .models import AuditCase, CaseAssessment
from .observability import DatabaseTraceSink

_AGENTS = {
    AssessmentKind.DOCUMENT_ANALYSIS: DocumentAnalysisAgent,
    AssessmentKind.INVESTIGATION: VatInvestigationAgent,
    AssessmentKind.REPORT_DRAFT: AuditReportAgent,
}


def _tax_period(case: AuditCase) -> str:
    return f"{case.tax_period_from.isoformat()} to {case.tax_period_to.isoformat()}"


def _activities(case: AuditCase) -> str:
    codes = case.taxpayer.activity_codes
    return "; ".join(activity_label(code) for code in codes) if codes else "none recorded"


def _findings_so_far(case: AuditCase, prior: list[CaseAssessment]) -> str:
    """Grounds the agent in what the case already holds, never in invented facts."""
    parts: list[str] = []
    if case.audited_before and case.previous_findings:
        parts.append(f"Previous audit: {case.previous_findings}")
    parts.extend(f"{item.kind.value}: {item.content}" for item in prior)
    return "\n\n".join(parts) if parts else "No findings recorded yet."


async def list_assessments(session: AsyncSession, case_id: uuid.UUID) -> list[CaseAssessment]:
    result = await session.execute(
        select(CaseAssessment)
        .where(CaseAssessment.case_id == case_id)
        .order_by(CaseAssessment.created_at.desc())
    )
    return list(result.scalars())


async def run_assessment(
    session: AsyncSession,
    case: AuditCase,
    kind: AssessmentKind,
    llm: LLMService,
    sink: DatabaseTraceSink,
    *,
    document_text: str = "",
) -> CaseAssessment:
    """Runs the agent for ``kind`` and stores the result with its provenance."""
    agent_class = _AGENTS[kind]
    agent = agent_class(llm)
    prior = await list_assessments(session, case.id)

    if kind is AssessmentKind.DOCUMENT_ANALYSIS:
        content = await agent.run(case_id=case.case_number, document_text=document_text)
    elif kind is AssessmentKind.INVESTIGATION:
        content = await agent.run(
            case_id=case.case_number,
            creation_reason=case.creation_reason,
            tax_period=_tax_period(case),
            activities=_activities(case),
            findings=_findings_so_far(case, prior),
        )
    else:
        content = await agent.run(
            case_id=case.case_number,
            taxpayer_name=case.taxpayer.name,
            tax_period=_tax_period(case),
            findings=_findings_so_far(case, prior),
            assessment=prior[0].content if prior else "No assessment recorded yet.",
        )

    spec = llm.model_for(agent.spec.role)
    assessment = CaseAssessment(
        case_id=case.id,
        kind=kind,
        content=content,
        model_role=agent.spec.role.value,
        target=llm.target_name,
        adapter=llm.adapter_name,
        model=spec.model,
        prompt_version=agent.spec.prompt.version,
        trace_id=sink.last_trace_id,
    )
    session.add(assessment)
    await session.flush()
    return assessment
