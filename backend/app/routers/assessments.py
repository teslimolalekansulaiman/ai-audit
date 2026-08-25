"""AI assessments and the audit trail behind them."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import assessments, services
from ..db import get_session
from ..domain.status import ASSESSMENT_KIND_LABELS, AssessmentKind
from ..llm import LLMConfigurationError, LLMRequestError, UnsupportedCapabilityError
from ..models import CaseAssessment, LLMTraceRecord
from ..observability import build_traced_llm_service
from ..schemas import AssessmentRequest, CaseAssessmentOut, LLMTraceOut, StatusEventOut

router = APIRouter(prefix="/cases/{case_id}", tags=["assessments"])


def _to_out(assessment: CaseAssessment) -> CaseAssessmentOut:
    return CaseAssessmentOut(
        id=assessment.id,
        kind=assessment.kind,
        kind_label=ASSESSMENT_KIND_LABELS[assessment.kind],
        content=assessment.content,
        created_at=assessment.created_at,
        model_role=assessment.model_role,
        target=assessment.target,
        adapter=assessment.adapter,
        model=assessment.model,
        prompt_version=assessment.prompt_version,
        trace_id=assessment.trace_id,
    )


async def _require_case(session: AsyncSession, case_id: uuid.UUID):
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return case


@router.get("/assessments", response_model=list[CaseAssessmentOut])
async def list_case_assessments(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> list[CaseAssessmentOut]:
    await _require_case(session, case_id)
    return [_to_out(item) for item in await assessments.list_assessments(session, case_id)]


@router.post("/assessments", response_model=CaseAssessmentOut, status_code=http_status.HTTP_201_CREATED)
async def create_case_assessment(
    case_id: uuid.UUID, payload: AssessmentRequest, session: AsyncSession = Depends(get_session)
) -> CaseAssessmentOut:
    """Runs the agent for the requested assessment kind.

    Failures are reported by cause rather than collapsed into one error: a model
    that cannot do what the agent requires is a different problem from a model
    that is unreachable, and from configuration that is not finished.
    """
    case = await _require_case(session, case_id)

    if payload.kind is AssessmentKind.DOCUMENT_ANALYSIS and not payload.document_text.strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="document_text is required for a document analysis.",
        )

    llm, sink = build_traced_llm_service()
    try:
        assessment = await assessments.run_assessment(
            session, case, payload.kind, llm, sink, document_text=payload.document_text
        )
    except UnsupportedCapabilityError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    except LLMConfigurationError as error:
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error
    except LLMRequestError as error:
        raise HTTPException(status_code=http_status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    return _to_out(assessment)


@router.get("/status-history", response_model=list[StatusEventOut])
async def read_status_history(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> list[StatusEventOut]:
    """Every transition the case has been through, oldest first."""
    case = await _require_case(session, case_id)
    await session.refresh(case, ["status_events"])
    return [StatusEventOut.model_validate(event, from_attributes=True) for event in case.status_events]


@router.get("/traces", response_model=list[LLMTraceOut])
async def read_case_traces(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> list[LLMTraceOut]:
    """AI executions recorded against this case, newest first."""
    case = await _require_case(session, case_id)
    result = await session.execute(
        select(LLMTraceRecord)
        .where(LLMTraceRecord.case_reference == case.case_number)
        .order_by(LLMTraceRecord.occurred_at.desc())
        .limit(100)
    )
    return [LLMTraceOut.model_validate(row, from_attributes=True) for row in result.scalars()]
