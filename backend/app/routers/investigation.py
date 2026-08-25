"""The VAT investigation workspace API."""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import services
from ..db import get_session
from ..domain.documents import DocumentKind, ValidationStatus, pack_for
from ..domain.spreadsheet import MAX_UPLOAD_BYTES, SpreadsheetError, checksum, inspect_workbook
from ..investigation import schemas as S
from ..investigation import service
from ..investigation.enums import EventType, RequestItemStatus, RequestStatus, RoundTrigger
from ..investigation.ingestion import ingest_document
from ..investigation.models import EvidenceSubmission, InvestigationEvent, RequestItem
from ..models import CaseDocument
from ..observability import build_traced_llm_service

router = APIRouter(prefix="/cases/{case_id}/investigation", tags=["investigation"])

RoundParam = Query(default=None, description="Round to view; defaults to the latest")


async def _require_case(session: AsyncSession, case_id: uuid.UUID):
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return case


# ------------------------------------------------------------ tab 1: data
@router.get("/summary", response_model=S.InvestigationSummary)
async def read_summary(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    await _require_case(session, case_id)
    return await service.summary(session, case_id)


@router.post("/documents", status_code=http_status.HTTP_201_CREATED)
async def upload_typed_documents(
    case_id: uuid.UUID,
    document_kind: DocumentKind = Form(..., description="What this document is"),
    request_item_id: uuid.UUID | None = Form(default=None),
    files: list[UploadFile] = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Attaches a typed document, parses it, and links it to a request if asked.

    Uploading into a slot that already holds a document supersedes the old one
    rather than deleting it: earlier rounds keep the version they analysed.
    """
    case = await _require_case(session, case_id)
    accepted, rejected = [], []

    for upload in files:
        filename = upload.filename or "unnamed"
        try:
            data = await upload.read()
            if len(data) > MAX_UPLOAD_BYTES:
                raise SpreadsheetError(
                    f"'{filename}' exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
                )
            info = inspect_workbook(filename, data)
            digest = checksum(data)

            duplicate = await session.scalar(
                select(CaseDocument).where(
                    CaseDocument.case_id == case_id,
                    CaseDocument.sha256 == digest,
                    CaseDocument.superseded_by.is_(None),
                )
            )
            if duplicate is not None:
                raise SpreadsheetError(
                    f"'{duplicate.filename}' has already been attached to this case (identical contents)."
                )

            previous = await session.scalar(
                select(CaseDocument).where(
                    CaseDocument.case_id == case_id,
                    CaseDocument.document_kind == document_kind,
                    CaseDocument.superseded_by.is_(None),
                )
            )

            document = CaseDocument(
                case_id=case_id,
                document_kind=document_kind,
                pack=pack_for(document_kind),
                validation_status=ValidationStatus.PROCESSING,
                filename=filename,
                content_type=upload.content_type or "application/octet-stream",
                size_bytes=len(data),
                sha256=digest,
                sheet_names=list(info.sheet_names),
                total_rows=info.total_rows,
                data=data,
            )
            session.add(document)
            await session.flush()

            if previous is not None and document_kind in (
                DocumentKind.VAT_RETURN,
                DocumentKind.SALES_REGISTER,
                DocumentKind.PURCHASE_REGISTER,
            ):
                previous.superseded_by = document.id

            dataset = await ingest_document(session, document)

            if request_item_id is not None:
                item = await session.get(RequestItem, request_item_id)
                if item is not None:
                    session.add(EvidenceSubmission(request_item_id=item.id, document_id=document.id))
                    item.status = RequestItemStatus.RECEIVED
                    session.add(
                        InvestigationEvent(
                            case_id=case_id,
                            event_type=EventType.EVIDENCE_RECEIVED,
                            title=f"Evidence received: {filename}",
                            detail={"document_kind": document_kind.value},
                            actor="Auditor",
                        )
                    )

            session.add(
                InvestigationEvent(
                    case_id=case_id,
                    event_type=EventType.DOCUMENT_UPLOADED,
                    title=f"{document_kind.value.replace('_', ' ').title()} uploaded",
                    detail={"filename": filename, "rows": dataset.row_count},
                    actor="Auditor",
                )
            )
            accepted.append(
                {
                    "id": str(document.id),
                    "filename": filename,
                    "document_kind": document_kind.value,
                    "parse_status": dataset.parse_status.value,
                    "row_count": dataset.row_count,
                    "parse_error": dataset.parse_error,
                }
            )
        except (SpreadsheetError, services.ConflictError) as error:
            rejected.append({"filename": filename, "reason": str(error)})
        finally:
            await upload.close()

    return {"accepted": accepted, "rejected": rejected, "case_number": case.case_number}


# ------------------------------------------------------------------ rounds
@router.post("/rounds", response_model=S.RoundSummary, status_code=http_status.HTTP_201_CREATED)
async def run_investigation_round(
    case_id: uuid.UUID, payload: S.RunRoundRequest, session: AsyncSession = Depends(get_session)
):
    """Runs a round over whatever data is present, then adds the AI and
    regulatory layers on top of the completed deterministic result."""
    from ..investigation.orchestrator import run_round

    case = await _require_case(session, case_id)
    trigger = (
        RoundTrigger(payload.trigger) if payload.trigger in RoundTrigger.__members__ else RoundTrigger.INITIAL
    )
    round_ = await run_round(session, case_id, trigger=trigger)

    llm, sink = build_traced_llm_service()
    await service.enrich_round(session, case_id, round_, llm, sink, case.case_number)
    return S.RoundSummary.model_validate(round_, from_attributes=True)


# --------------------------------------------------------------- tab views
@router.get("/validation", response_model=S.ValidationView)
async def read_validation(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.validation(session, case_id, round)


@router.get("/validation/{rule_code}/exceptions", response_model=list[S.RuleExceptionOut])
async def read_rule_exceptions(
    case_id: uuid.UUID,
    rule_code: str,
    round: int | None = RoundParam,
    session: AsyncSession = Depends(get_session),
):
    await _require_case(session, case_id)
    return await service.rule_exceptions(session, case_id, round, rule_code)


@router.get("/reconciliation", response_model=S.ReconciliationView)
async def read_reconciliation(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.reconciliation_view(session, case_id, round)


@router.get("/flags", response_model=S.FlagsView)
async def read_flags(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.flags_view(session, case_id, round)


@router.get("/flags/{flag_id}", response_model=S.FlagDetail)
async def read_flag(
    case_id: uuid.UUID,
    flag_id: uuid.UUID,
    round: int | None = RoundParam,
    session: AsyncSession = Depends(get_session),
):
    await _require_case(session, case_id)
    detail = await service.flag_detail(session, case_id, flag_id, round)
    if detail is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="This flag was not raised in the selected round.",
        )
    return detail


@router.get("/evidence", response_model=S.EvidenceView)
async def read_evidence(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.evidence_view(session, case_id, round)


@router.get("/regulatory", response_model=S.RegulatoryView)
async def read_regulatory(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.regulatory_view(session, case_id, round)


@router.get("/assessment", response_model=S.AssessmentView)
async def read_assessment(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.assessment_view(session, case_id, round)


@router.get("/timeline", response_model=S.TimelineView)
async def read_timeline(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    await _require_case(session, case_id)
    return await service.timeline(session, case_id)


# ------------------------------------------------------------- auditor acts
@router.patch("/recommendations/{recommendation_id}", response_model=S.RecommendationOut)
async def update_recommendation(
    case_id: uuid.UUID,
    recommendation_id: uuid.UUID,
    payload: S.RecommendationUpdate,
    session: AsyncSession = Depends(get_session),
):
    await _require_case(session, case_id)
    record = await service.update_recommendation(session, recommendation_id, payload)
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")
    view = await service.evidence_view(session, case_id, None)
    for item in view.recommendations:
        if item.id == recommendation_id:
            return item
    raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")


@router.post("/requests", response_model=S.TaxpayerRequestOut, status_code=http_status.HTTP_201_CREATED)
async def create_taxpayer_request(
    case_id: uuid.UUID, payload: S.CreateRequestBody, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    request = await service.create_request(session, case_id, payload)
    if request is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Approve at least one recommendation before creating a request.",
        )
    view = await service.evidence_view(session, case_id, None)
    return next(r for r in view.requests if r.id == request.id)


@router.patch("/requests/{request_id}", response_model=S.TaxpayerRequestOut)
async def update_taxpayer_request(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.RequestStatusUpdate,
    session: AsyncSession = Depends(get_session),
):
    await _require_case(session, case_id)
    request = await service.update_request_status(session, request_id, RequestStatus(payload.status))
    if request is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Request not found.")
    view = await service.evidence_view(session, case_id, None)
    return next(r for r in view.requests if r.id == request_id)


@router.post("/flags/{flag_id}/decision", status_code=http_status.HTTP_201_CREATED)
async def record_flag_decision(
    case_id: uuid.UUID,
    flag_id: uuid.UUID,
    payload: S.DecisionBody,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_case(session, case_id)
    latest = await service.resolve_round(session, case_id, None)
    decision = await service.record_decision(
        session, case_id, flag_id, payload, latest.round_number if latest else 1
    )
    if decision is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Flag not found.")
    return {
        "decision": decision.decision.value,
        "rationale": decision.rationale,
        "decided_by": decision.decided_by,
        "creates_finding": decision.decision.value == "CONFIRM_FINDING",
    }
