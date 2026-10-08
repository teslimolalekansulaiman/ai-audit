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
from ..identity import Actor
from ..investigation import clocks
from ..investigation.schemas import ResponseClockOut
from ..investigation.sla import ACTIONABLE, Ladder, ResponseState
from ..observability import build_traced_llm_service
from ..schemas import (
    AuditCaseCreate,
    AuditCaseOut,
    CaseDraftOut,
    CaseNumberOut,
    CaseRemovalOut,
    CaseStatusUpdate,
    TaxpayerActivitiesUpdate,
)

router = APIRouter(prefix="/cases", tags=["cases"])


async def _with_response(session: AsyncSession, cases: list) -> list[AuditCaseOut]:
    """Attaches each case's response clock, in one pass over the whole list.

    Batched deliberately. Asking per case turns one caseload screen into as
    many round trips as it has rows, which is invisible on a developer's dozen
    cases and unusable on a real officer's.
    """
    standard = Ladder.configured()
    headline = await clocks.headline(session, [case.id for case in cases], ladder=standard)
    described = standard.describe()
    return [
        services.serialize_case(
            case,
            ResponseClockOut.of(found, described) if (found := headline.get(case.id)) else None,
        )
        for case in cases
    ]


@router.get("", response_model=list[AuditCaseOut])
async def list_cases(
    session: AsyncSession = Depends(get_session),
    status: CaseStatus | None = Query(default=None, description="Filter by workflow status"),
    search: str | None = Query(default=None, description="Match company, case number, TIN or VAT number"),
    officer: str | None = Query(default=None, description="Only cases assigned to this audit officer"),
    response: ResponseState | None = Query(
        default=None, description="Filter by where the taxpayer stands on the oldest open request"
    ),
    needs_action: bool = Query(
        default=False,
        description="Only cases where a reminder or a decision is due, as against waiting",
    ),
) -> list[AuditCaseOut]:
    cases = await services.list_cases(session, status=status, search=search, officer=officer)
    serialized = await _with_response(session, cases)

    # Filtered here rather than in SQL because the state is derived: there is
    # no column to select on, and adding one would reintroduce exactly the
    # staleness deriving it avoids.
    if response is not None:
        serialized = [case for case in serialized if case.response and case.response.state is response]
    if needs_action:
        serialized = [case for case in serialized if case.response and case.response.state in ACTIONABLE]
    return serialized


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
    return (await _with_response(session, [case]))[0]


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
    return (await _with_response(session, [case]))[0]


@router.put("/{case_id}/taxpayer/activities", response_model=AuditCaseOut)
async def set_taxpayer_activities(
    case_id: uuid.UUID,
    payload: TaxpayerActivitiesUpdate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> AuditCaseOut:
    """Records the taxpayer's registered activities on a case opened without them.

    Every reading is asked against the trade, so a case opened before the
    sector was known reads every purchase and receipt as belonging to no
    business at all. This is where that is put right, from the case it was
    noticed on.
    """
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    case = await services.set_activities(session, case, payload.activity_codes, actor=actor)
    await session.commit()
    await session.refresh(case.taxpayer, ["activities"])
    return (await _with_response(session, [case]))[0]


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
