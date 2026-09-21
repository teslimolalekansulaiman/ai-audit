"""Audit case endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from .. import case_removal, services
from ..ai.agents import CaseDraftAgent
from ..ai.case_draft import draft_case
from ..db import get_session
from ..domain.status import CaseStatus
from ..observability import build_traced_llm_service
from ..schemas import (
    AuditCaseCreate,
    AuditCaseOut,
    CaseDraftOut,
    CaseNumberOut,
    CaseRemovalOut,
    CaseStatusUpdate,
)

router = APIRouter(prefix="/cases", tags=["cases"])


@router.get("", response_model=list[AuditCaseOut])
async def list_cases(
    session: AsyncSession = Depends(get_session),
    status: CaseStatus | None = Query(default=None, description="Filter by workflow status"),
    search: str | None = Query(default=None, description="Match company, case number, TIN or VAT number"),
    officer: str | None = Query(default=None, description="Only cases assigned to this audit officer"),
) -> list[AuditCaseOut]:
    cases = await services.list_cases(session, status=status, search=search, officer=officer)
    return [services.serialize_case(case) for case in cases]


# Declared before /{case_id} so the literal path is not parsed as a UUID.
@router.get("/next-number", response_model=CaseNumberOut)
async def next_case_number(session: AsyncSession = Depends(get_session)) -> CaseNumberOut:
    """Next audit case ID available for the current year."""
    return CaseNumberOut(case_number=await services.allocate_case_number(session))


# Also before /{case_id}, and a POST because it calls a model rather than
# reading a resource: the reply is not cacheable and is different every time.
@router.post("/draft", response_model=CaseDraftOut)
async def draft_new_case() -> CaseDraftOut:
    """A suggested taxpayer and case for the auditor to review before saving.

    Nothing is written: the draft is returned to the form, where every value
    stays editable and the auditor is the one who creates the case.
    """
    llm, _ = build_traced_llm_service()
    draft = await draft_case(CaseDraftAgent(llm))
    return CaseDraftOut(
        drafted=draft.drafted,
        reason=draft.reason,
        name=draft.name,
        address=draft.address,
        activity_codes=draft.activity_codes,
        size=draft.size,
        tin=draft.tin,
        vat_number=draft.vat_number,
        phone=draft.phone,
        email=draft.email,
        creation_reason=draft.creation_reason,
        audited_before=draft.audited_before,
        previous_findings=draft.previous_findings,
    )


@router.get("/{case_id}", response_model=AuditCaseOut)
async def get_case(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> AuditCaseOut:
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return services.serialize_case(case)


@router.post("", response_model=AuditCaseOut, status_code=http_status.HTTP_201_CREATED)
async def create_case(payload: AuditCaseCreate, session: AsyncSession = Depends(get_session)) -> AuditCaseOut:
    try:
        case = await services.create_case(session, payload)
    except services.ConflictError as error:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(error)) from error
    return services.serialize_case(case)


@router.patch("/{case_id}/status", response_model=AuditCaseOut)
async def update_case_status(
    case_id: uuid.UUID,
    payload: CaseStatusUpdate,
    session: AsyncSession = Depends(get_session),
) -> AuditCaseOut:
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    try:
        case = await services.update_status(session, case, payload.status, payload.note)
    except services.ConflictError as error:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(error)) from error
    return services.serialize_case(case)


@router.get("/{case_id}/removal", response_model=CaseRemovalOut)
async def case_removal_preview(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> CaseRemovalOut:
    """What deleting this case would take with it, before anything is deleted.

    A separate read rather than a field on the case: it counts five tables, and
    the caseload screen lists every case the officer has. Paying for those
    counts on a list nobody is deleting from would make the list slower for the
    sake of a confirmation dialog that is usually never opened.
    """
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return CaseRemovalOut.model_validate(await case_removal.what_would_go(session, case))


@router.delete("/{case_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_case(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> Response:
    """Removes the case and its whole file. Nothing here is recoverable."""
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    await case_removal.delete_case(session, case)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
