"""The VAT investigation workspace API."""

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi import status as http_status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import services
from ..ai import AccountRoleAgent, AskedForAgent, TaxpayerReplyAgent, drafting
from ..ai.agents import EmailTranslationAgent, ImportSupplierAgent
from ..ai.criteria import Label
from ..ai.translation import translate_to_arabic
from ..db import get_session
from ..domain import identity
from ..domain.accounts import AccountRole, parse_role
from ..domain.documents import (
    DOCUMENT_KIND_LABELS,
    DocumentKind,
    DocumentPack,
    EvidenceSufficiency,
    ValidationStatus,
)
from ..domain.spreadsheet import (
    MAX_UPLOAD_BYTES,
    SpreadsheetError,
    WorkbookInfo,
    checksum,
    inspect_workbook,
)
from ..identity import Actor
from ..ingest.classify import check_consistency, compatible
from ..ingest.workbook import read_sheet
from ..investigation import (
    account_roles,
    activity_profile,
    agent_service,
    ask_drafting,
    ask_review,
    bank_accounts,
    breakdown,
    chat_service,
    citing,
    classification,
    classification_service,
    clocks,
    completeness,
    counterparty,
    deductibility_service,
    determination,
    docx_template,
    findings_page,
    group_decisions,
    group_store,
    hypothesis_service,
    import_suppliers,
    line_parts,
    mappings,
    notice,
    populations,
    progress,
    reading_groups,
    reading_service,
    receipts,
    receipts_service,
    register,
    register_actions,
    relationships,
    reply_review,
    reset,
    service,
    superseding,
    sweep_service,
    taxpayer_names,
)
from ..investigation import outcome as outcome_service
from ..investigation import (
    readings as readings_service,
)
from ..investigation import report as report_service
from ..investigation import schemas as S
from ..investigation.breakdown import Figure
from ..investigation.correspondence import without_rule_references as corr_without_rules
from ..investigation.enums import (
    NON_RESPONSE_TREATMENT_LABELS,
    PENALTY_LIMB_LABELS,
    PENALTY_POSITION_LABELS,
    ROW_VERDICT_LABELS,
    AccountSource,
    AliasSource,
    ClassifiedBy,
    CorrespondenceType,
    EventType,
    FindingOrigin,
    GroupDecision,
    OverrideAction,
    ReadingSource,
    ReconciliationKind,
    ReportStatus,
    RequestStatus,
    RoundTrigger,
    RowVerdict,
)
from ..investigation.ingestion import (
    attach_document,
    rebuild_dataset,
)
from ..investigation.models import (
    Correspondence,
    EvidenceSubmission,
    Finding,
    InvestigationEvent,
    InvestigationRound,
    PackSheet,
    RequestItem,
    TaxpayerRequest,
)
from ..investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from ..investigation.sheet_reading import SheetReader, agrees, disputes, read_columns
from ..investigation.sla import Ladder
from ..llm import LLMService
from ..models import AuditCase, CaseDocument
from ..observability import build_traced_llm_service
from ..rag import source as rag_source

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cases/{case_id}/investigation", tags=["investigation"])

RoundParam = Query(default=None, description="Round to view; defaults to the latest")


#: How the screen names each route an ask reached the record by. An auditor
#: weighing a gap needs to know whether the ask was one they built item by item
#: or one a model read out of their prose.
_ASK_SOURCE_LABELS = {
    completeness.AskSource.REQUEST_ITEM: "On the evidence request",
    completeness.AskSource.EMAIL: "Read from the email you sent",
    completeness.AskSource.TEMPLATE: "A schedule you sent to be filled in",
}


async def _require_case(session: AsyncSession, case_id: uuid.UUID):
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return case


async def _pack_for_upload(
    session: AsyncSession, case_id: uuid.UUID, request_item_id: uuid.UUID | None
) -> DocumentPack:
    """Where an arriving document belongs.

    Attached against an item, it is evidence. Attached against nothing, it is
    part of the opening pack - unless something has already been asked for, in
    which case it is a taxpayer sending a document nobody requested. §6 wants
    that preserved as unsolicited rather than discarded or quietly filed as
    though it had always been there: it may be exactly what settles an issue,
    and it may equally be a taxpayer answering a different question.
    """
    if request_item_id is not None:
        return DocumentPack.ADDITIONAL
    asked = await session.scalar(
        select(func.count(TaxpayerRequest.id)).where(
            TaxpayerRequest.case_id == case_id,
            TaxpayerRequest.status.not_in(
                (RequestStatus.DRAFT, RequestStatus.APPROVED),
            ),
        )
    )
    return DocumentPack.UNSOLICITED if asked else DocumentPack.INITIAL


# ------------------------------------------------------------ tab 1: data
@router.get("/summary", response_model=S.InvestigationSummary)
async def read_summary(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    await _require_case(session, case_id)
    return await service.summary(session, case_id)


@router.post("/documents", status_code=http_status.HTTP_201_CREATED)
async def upload_documents(
    case_id: uuid.UUID,
    actor: Actor,
    document_kind: DocumentKind | None = Form(
        default=None, description="What these workbooks are. Omit to have each sheet classified."
    ),
    request_item_id: uuid.UUID | None = Form(default=None),
    files: list[UploadFile] = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Attaches any number of workbooks and works out what each sheet holds.

    Without a stated kind every worksheet is classified on its own, so an
    auditor can drop whatever the taxpayer sent - a workbook whose three tabs
    are the return and both registers, or a year of monthly registers as twelve
    files - and the engine says what it found. A stated kind, which is how a
    request item is answered, is taken at its word.

    Sheets assigned to the same kind are read into one population, so a kind can
    span several files. Nothing is superseded silently: an added workbook adds
    to what is there. An updated version of a file goes in through
    :func:`replace_document`, which takes the old one's place.
    """
    case = await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    reader = SheetReader.over(llm, case.case_number)
    accepted, rejected, detected = [], [], []
    touched: set[DocumentKind] = set()
    #: Items answered in this batch, settled once every dataset is rebuilt.
    answered: dict[uuid.UUID, RequestItem] = {}

    for upload in files:
        filename = upload.filename or "unnamed"
        try:
            data, info, digest = await _read_upload(upload)
            duplicate = await _live_duplicate(session, case_id, digest)
            if duplicate is not None:
                raise SpreadsheetError(
                    f"'{duplicate.filename}' has already been attached to this case (identical contents)."
                )

            document = CaseDocument(
                case_id=case_id,
                document_kind=document_kind or DocumentKind.OTHER,
                # Answering a request makes it evidence; anything else the
                # auditor attaches themselves is part of the pack - until a
                # request has actually gone out, after which an arrival
                # attributed to no item is a taxpayer answering something we
                # did not ask, and filing that with the opening pack loses the
                # one fact that makes it worth a second look.
                pack=await _pack_for_upload(session, case_id, request_item_id),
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

            sheets = await attach_document(session, document, stated_kind=document_kind, reader=reader)
            if not any(sheet.document_kind for sheet in sheets):
                document.validation_status = ValidationStatus.UPLOADED
            touched.update(sheet.document_kind for sheet in sheets if sheet.document_kind)
            detected.extend(_detected(filename, sheets))

            if request_item_id is not None:
                item = await session.get(RequestItem, request_item_id)
                if item is not None:
                    session.add(EvidenceSubmission(request_item_id=item.id, document_id=document.id))
                    await session.flush()
                    # Settled below rather than here. What an item is now
                    # depends on what the file turned out to hold, and the
                    # dataset that answers that is not built until every
                    # upload in this batch has been attached - matching here
                    # would read every response as unparsable.
                    answered[item.id] = item
                    session.add(
                        InvestigationEvent(
                            case_id=case_id,
                            event_type=EventType.EVIDENCE_RECEIVED,
                            title=f"Evidence received: {filename}",
                            detail={"document_kind": document.document_kind.value},
                            actor=actor,
                        )
                    )

            session.add(
                InvestigationEvent(
                    case_id=case_id,
                    event_type=EventType.DOCUMENT_UPLOADED,
                    title=f"{filename} attached",
                    detail={"filename": filename, "sheets": _sheets_filed(sheets)},
                    actor=actor,
                )
            )
            accepted.append(
                {
                    "id": str(document.id),
                    "filename": filename,
                    "document_kind": document.document_kind.value,
                    "sheets": len(sheets),
                    "assigned": len([s for s in sheets if s.document_kind]),
                }
            )
        except (SpreadsheetError, services.ConflictError) as error:
            rejected.append({"filename": filename, "reason": str(error)})
        finally:
            await upload.close()

    parsed = await _rebuild(session, case_id, touched, reader)

    # Now that what arrived has been read, decide what it answers. A request
    # item is no longer closed by the fact that something turned up: the match
    # reads the file, and only a response that is the right kind and reaches
    # what was asked for settles anything.
    for item in answered.values():
        await service.resettle_request(session, item)
    if answered:
        await session.flush()

    return {
        "accepted": accepted,
        "rejected": rejected,
        "detected": detected,
        "datasets": parsed,
        "case_number": case.case_number,
    }


async def _read_upload(upload: UploadFile) -> tuple[bytes, WorkbookInfo, str]:
    """The bytes of an uploaded workbook, what it holds, and its checksum.

    Raises :class:`SpreadsheetError` for a file over the limit or one that is
    not a workbook.
    """
    filename = upload.filename or "unnamed"
    data = await upload.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise SpreadsheetError(f"'{filename}' exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
    return data, inspect_workbook(filename, data), checksum(data)


async def _live_duplicate(session: AsyncSession, case_id: uuid.UUID, digest: str) -> CaseDocument | None:
    """A received document on the case with exactly these contents.

    Only against live documents facing the same way. The blank schedules an
    auditor sends out are stored on the same case, and a taxpayer returning one
    unchanged - or an auditor attaching the workbook they emailed - used to be
    refused as a duplicate of the copy that went out, which is two different
    facts about one file.
    """
    return await session.scalar(
        select(CaseDocument).where(
            CaseDocument.case_id == case_id,
            CaseDocument.sha256 == digest,
            CaseDocument.superseded_by.is_(None),
            CaseDocument.pack != DocumentPack.OUTBOUND,
        )
    )


def _detected(filename: str, sheets: list[PackSheet]) -> list[dict]:
    """What each sheet of an attached workbook was filed as, and read as."""
    return [
        {
            "filename": filename,
            "sheet_name": sheet.sheet_name,
            # What the sheet is filed as - null while it waits for a person.
            "document_kind": sheet.document_kind.value if sheet.document_kind else None,
            "kind_label": (DOCUMENT_KIND_LABELS[sheet.document_kind] if sheet.document_kind else None),
            # What the engine read, and how sure it was. Reported against its
            # own kind: a confidence quoted beside a kind the engine did not
            # choose asserts a certainty nobody has.
            "detected_kind": sheet.detected_kind.value if sheet.detected_kind else None,
            "confidence": float(sheet.detection_confidence or 0),
            "reason": sheet.detection_reason,
            "rows": sheet.data_rows,
        }
        for sheet in sheets
    ]


def _sheets_filed(sheets: list[PackSheet]) -> list[dict]:
    return [
        {
            "sheet_name": sheet.sheet_name,
            "document_kind": (sheet.document_kind.value if sheet.document_kind else None),
        }
        for sheet in sheets
    ]


async def _confirm(
    session: AsyncSession,
    sheet: PackSheet,
    kind: DocumentKind,
    *,
    by: str,
    override_reason: str = "",
) -> None:
    """Records a sheet's kind as settled, after checking the sheet agrees.

    The check is not a veto - the auditor can always overrule it - but a
    contradiction has to be answered rather than clicked past, because the
    mis-assignment it catches is invisible downstream. A purchase register
    confirmed as sales produces a perfectly coherent analysis of the wrong side
    of the return, and no rule further along has any way to notice.
    """
    report = await _consistency(session, sheet, kind)
    # A model's blind reading of the rows that lands on the kind chosen
    # answers the headings' objection: the auditor and the rows agree, and
    # the record shows both. It never raises one - a kind the auditor picks
    # against the model's reading is theirs to pick.
    if report is not None and report.blocks and not override_reason.strip() and not agrees(sheet, kind):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=report.reason,
        )

    sheet.document_kind = kind
    sheet.assigned_by = ClassifiedBy.AUDITOR_CONFIRMED
    sheet.confirmed_at = datetime.now(UTC)
    sheet.confirmed_by = by
    sheet.consistency = report.as_dict() if report is not None else {}
    sheet.override_reason = override_reason.strip()


async def _consistency(session: AsyncSession, sheet: PackSheet, kind: DocumentKind):
    """Runs the structural check, or returns None if the sheet cannot be read."""
    document = await session.get(CaseDocument, sheet.document_id)
    if document is None or not document.data:
        return None
    try:
        _, rows = read_sheet(document.data, sheet.sheet_name)
    except Exception:
        # A sheet that will not open is a parse problem the pack already
        # reports; it is not evidence for or against the chosen kind.
        return None
    return check_consistency(sheet.sheet_name, rows, kind)


async def _rebuild(
    session: AsyncSession,
    case_id: uuid.UUID,
    kinds: set[DocumentKind],
    reader: SheetReader | None = None,
) -> list[dict]:
    """Reparses each affected kind, and reports what its population now is.

    With a reader, the fields a filed table's headings left open are read
    first, so the parse applies what the checks accepted. Without one - a
    workbook taken off the case - nothing new is read.
    """
    await read_columns(session, case_id, kinds, reader)
    results = []
    for kind in sorted(kinds, key=lambda k: k.value):
        dataset = await rebuild_dataset(session, case_id, kind)
        if dataset is None:
            continue
        results.append(
            {
                "document_kind": kind.value,
                "kind_label": DOCUMENT_KIND_LABELS[kind],
                "parse_status": dataset.parse_status.value,
                "row_count": dataset.row_count,
                "sources": len(dataset.sources or []),
                "parse_error": dataset.parse_error,
            }
        )
    return results


@router.patch("/documents/sheets/{sheet_id}", status_code=http_status.HTTP_200_OK)
async def assign_sheet(
    case_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: S.SheetAssignment,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Says what a worksheet is, or sets it aside.

    Naming the kind confirms it, and confirmation is what makes the sheet
    readable at all. Both kinds are reparsed - the one the sheet left and the
    one it joined - so no dataset is left holding rows that are no longer
    assigned to it.

    Refused with 409 when the sheet's own columns argue for a different kind and
    no reason for overruling that was given.
    """
    payload.assigned_by = actor  # the caller's claim is not evidence
    case = await _require_case(session, case_id)
    sheet = await session.get(PackSheet, sheet_id)
    if sheet is None or sheet.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Worksheet not found.")

    touched: set[DocumentKind] = set()
    if sheet.document_kind is not None:
        touched.add(sheet.document_kind)

    if payload.included is not None:
        sheet.included = payload.included
        # Setting a sheet aside settles it as surely as naming it does. Both are
        # a person deciding what happens to this worksheet, which is the only
        # thing the confirmation gate is actually waiting for.
        if not payload.included and sheet.confirmed_at is None:
            sheet.confirmed_at = datetime.now(UTC)
            sheet.confirmed_by = actor
    if payload.document_kind is not None:
        await _confirm(
            session,
            sheet,
            payload.document_kind,
            by=payload.assigned_by,
            override_reason=payload.override_reason,
        )
        sheet.included = True if payload.included is None else payload.included
        touched.add(payload.document_kind)

    await session.flush()
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.SHEET_ASSIGNED,
            title=f"{sheet.sheet_name} assigned",
            detail={
                "sheet_name": sheet.sheet_name,
                "document_kind": sheet.document_kind.value if sheet.document_kind else None,
                "included": sheet.included,
                "consistency": (sheet.consistency or {}).get("verdict"),
                "override_reason": sheet.override_reason or None,
            },
            actor=actor,
        )
    )
    llm, _ = build_traced_llm_service()
    datasets = await _rebuild(session, case_id, touched, SheetReader.over(llm, case.case_number))
    await session.commit()
    return {"sheet_id": str(sheet.id), "datasets": datasets}


@router.post(
    "/documents/sheets/confirm",
    response_model=S.SheetConfirmationResult,
    status_code=http_status.HTTP_200_OK,
)
async def confirm_sheets(
    case_id: uuid.UUID,
    payload: S.SheetConfirmation,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> S.SheetConfirmationResult:
    """Accepts the detected kind for every worksheet still awaiting one.

    Required confirmation would be unusable without this: a twelve-tab workbook
    the classifier read correctly should cost one action, not twelve. What it
    will not do is sweep up the sheets that actually need a person - anything
    the classifier could not name, anything whose columns contradict what it
    proposed, and anything dropped on a card its columns argue against. The
    last is a disagreement between the auditor and the reading, and accepting
    the reading would settle it against the auditor without asking: a purchase
    register held because its headings read as sales would be filed as sales.
    """
    payload.confirmed_by = actor  # the caller's claim is not evidence
    case = await _require_case(session, case_id)

    query = (
        select(PackSheet)
        .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
        .where(
            PackSheet.case_id == case_id,
            PackSheet.confirmed_at.is_(None),
            CaseDocument.superseded_by.is_(None),
        )
    )
    if payload.sheet_ids:
        query = query.where(PackSheet.id.in_(payload.sheet_ids))
    sheets = (await session.execute(query.order_by(PackSheet.position))).scalars().all()

    confirmed, needs_attention, touched = 0, [], set()
    for sheet in sheets:
        proposed = sheet.document_kind or sheet.detected_kind
        if proposed is None:
            needs_attention.append(sheet)
            continue
        stated = (sheet.consistency or {}).get("stated")
        if stated and not compatible(DocumentKind(stated), proposed):
            needs_attention.append(sheet)
            continue
        # A model that read the rows as something else is a second reading
        # nobody has settled, and one click is not a person settling it.
        if disputes(sheet, proposed):
            needs_attention.append(sheet)
            continue
        report = await _consistency(session, sheet, proposed)
        if report is not None and report.blocks and not agrees(sheet, proposed):
            needs_attention.append(sheet)
            continue

        sheet.document_kind = proposed
        sheet.assigned_by = ClassifiedBy.AUDITOR_CONFIRMED
        sheet.confirmed_at = datetime.now(UTC)
        sheet.confirmed_by = actor
        sheet.consistency = report.as_dict() if report is not None else {}
        # Confirming a kind includes the sheet, as naming one does. A sheet the
        # classifier read too weakly to propose arrives left out, and was
        # confirmed and still left out - counted as confirmed, fed nothing.
        sheet.included = True
        confirmed += 1
        touched.add(proposed)

    if confirmed:
        session.add(
            InvestigationEvent(
                case_id=case_id,
                event_type=EventType.DOCUMENT_UPLOADED,
                title=f"{confirmed} worksheet(s) confirmed",
                detail={
                    "confirmed": confirmed,
                    "kinds": sorted(kind.value for kind in touched),
                    "left_for_review": len(needs_attention),
                },
                actor=actor,
            )
        )
    await session.flush()
    llm, _ = build_traced_llm_service()
    datasets = await _rebuild(session, case_id, touched, SheetReader.over(llm, case.case_number))
    await session.commit()

    out = []
    for sheet in needs_attention:
        document = await session.get(CaseDocument, sheet.document_id)
        if document is not None:
            out.append(service._sheet_out(sheet, document))
    return S.SheetConfirmationResult(
        confirmed=confirmed,
        needs_attention=out,
        datasets={entry["document_kind"]: entry["row_count"] for entry in datasets},
    )


@router.delete("/documents/{document_id}", status_code=http_status.HTTP_200_OK)
async def detach_document(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Takes a workbook out of the case's current data and reparses whatever it fed.

    Earlier rounds are untouched. A round pins the dataset versions it read, so
    a file any round read is kept for it - withdrawn from current data rather
    than deleted, which the round's pin would refuse - and every screen of that
    round goes on showing it as it was. A file no round read is deleted.
    """
    await _require_case(session, case_id)
    document = await session.get(CaseDocument, document_id)
    if document is None or document.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if document.superseded_by is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"{document.filename} is already out of the current data.",
        )

    taken = await superseding.take_off(session, document)
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.DOCUMENT_REMOVED,
            title=(
                f"{taken.filename} withdrawn, kept for the rounds that read it"
                if taken.kept_for
                else f"{taken.filename} detached"
            ),
            detail={
                "filename": taken.filename,
                "kinds": sorted(k.value for k in taken.kinds),
                "kept_for_rounds": list(taken.kept_for),
            },
            actor=actor,
        )
    )
    datasets = await _rebuild(session, case_id, set(taken.kinds))
    await session.commit()
    return {
        "detached": taken.filename,
        "kept_for_rounds": list(taken.kept_for),
        "message": superseding.kept_message(taken.filename, taken.kept_for),
        "datasets": datasets,
    }


@router.post("/documents/{document_id}/replace", status_code=http_status.HTTP_201_CREATED)
async def replace_document(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    actor: Actor,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Puts an updated version of a file in the place of the one on the case.

    The usual reason is a taxpayer sending a corrected register after the
    first round. Attached beside the first, it was read into one population
    with it - every invoice twice - and detaching the first was refused once a
    round had read it. Here the new file takes the old one's place: the next
    round reads it, the old one leaves current data, and every round that read
    the old one keeps it and goes on showing it.

    It is expected to be what the old one was, the way a file dropped on a pack
    card is, and checked against its own columns in the same way. It sits in
    the old one's pack and answers what the old one answered.
    """
    case = await _require_case(session, case_id)
    old = await session.get(CaseDocument, document_id)
    if old is None or old.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if old.superseded_by is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"{old.filename} is already out of the current data.",
        )
    if old.pack is DocumentPack.OUTBOUND:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"{old.filename} went to the taxpayer; only a document received can be replaced.",
        )

    filename = file.filename or "unnamed"
    try:
        data, info, digest = await _read_upload(file)
    except SpreadsheetError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    finally:
        await file.close()
    if digest == old.sha256:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"'{filename}' is identical to '{old.filename}', so there is nothing to replace.",
        )
    duplicate = await _live_duplicate(session, case_id, digest)
    if duplicate is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"'{duplicate.filename}' has already been attached to this case (identical contents).",
        )

    stated = await superseding.single_kind(session, old.id)
    llm, _ = build_traced_llm_service()
    reader = SheetReader.over(llm, case.case_number)
    document = CaseDocument(
        case_id=case_id,
        document_kind=stated or DocumentKind.OTHER,
        pack=old.pack,
        validation_status=ValidationStatus.PROCESSING,
        filename=filename,
        content_type=file.content_type or "application/octet-stream",
        size_bytes=len(data),
        sha256=digest,
        sheet_names=list(info.sheet_names),
        total_rows=info.total_rows,
        data=data,
    )
    session.add(document)
    await session.flush()
    sheets = await attach_document(session, document, stated_kind=stated, reader=reader)
    if not any(sheet.document_kind for sheet in sheets):
        document.validation_status = ValidationStatus.UPLOADED

    carried = await superseding.carry_requests(session, old, document)
    taken = await superseding.take_off(session, old, replaced_by=document)
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.DOCUMENT_UPLOADED,
            title=f"{filename} attached in place of {taken.filename}",
            detail={"filename": filename, "sheets": _sheets_filed(sheets), "replaces": taken.filename},
            actor=actor,
        )
    )
    # Received against each item the old file answered, as an upload against
    # the item is: the request's history otherwise shows it answered by a file
    # that is no longer what answers it.
    for item in carried:
        session.add(
            InvestigationEvent(
                case_id=case_id,
                event_type=EventType.EVIDENCE_RECEIVED,
                title=f"Evidence received: {filename}",
                detail={
                    "document_kind": document.document_kind.value,
                    "request_item_id": str(item.id),
                    "replaces": taken.filename,
                },
                actor=actor,
            )
        )
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.DOCUMENT_REMOVED,
            title=(
                f"{taken.filename} replaced by {filename}, kept for the rounds that read it"
                if taken.kept_for
                else f"{taken.filename} replaced by {filename}"
            ),
            detail={
                "filename": taken.filename,
                "kinds": sorted(k.value for k in taken.kinds),
                "replaced_by": filename,
                "kept_for_rounds": list(taken.kept_for),
            },
            actor=actor,
        )
    )

    touched = set(taken.kinds) | {sheet.document_kind for sheet in sheets if sheet.document_kind}
    parsed = await _rebuild(session, case_id, touched, reader)
    for item in carried:
        await service.resettle_request(session, item)
    await session.commit()
    return {
        "replaced": taken.filename,
        "kept_for_rounds": list(taken.kept_for),
        "message": superseding.kept_message(taken.filename, taken.kept_for, replacement=filename),
        "accepted": {
            "id": str(document.id),
            "filename": filename,
            "document_kind": document.document_kind.value,
            "sheets": len(sheets),
            "assigned": len([s for s in sheets if s.document_kind]),
        },
        "detected": _detected(filename, sheets),
        "datasets": parsed,
    }


# ------------------------------------------------------------------ rounds
async def _read_beyond_the_checks(
    session: AsyncSession, case: AuditCase, round_number: int, llm: LLMService, *, deposits_read: bool = False
) -> None:
    """The half of a round no deterministic check performs.

    The regulations against this file, the descriptions in the registers, the
    wordings on the bank statement, and the questions the totals themselves
    raise. None of it is measurement, and all of it is what an auditor does
    before they look at a rule - so it belongs in the round the auditor asked
    for, not behind a second button they have to know to press.

    It needs the corpus, which is why the source is built here rather than
    inside the pass: retrieval is configured at the edge, and the investigation
    is handed something that answers rather than something it has to construct.
    """
    regulation = await rag_source.build(
        session,
        llm,
        period_start=case.tax_period_from,
        period_end=case.tax_period_to,
        case_id=case.case_number,
    )
    _, refused = await hypothesis_service.investigate(
        session,
        case.id,
        round_number,
        llm,
        regulation=regulation,
        actor="System",
        deposits_read=deposits_read,
    )
    if refused:
        # Reported rather than dropped. A round that measured everything and
        # read nothing looks on screen exactly like one that read and found
        # nothing, and the auditor has no way to tell them apart afterwards.
        progress.step(case.id, "reading-refused", f"Nothing was read beyond the checks: {refused}")


@router.get("/pending", response_model=S.PendingOut)
async def read_pending(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> S.PendingOut:
    """What this case is still waiting on, read before a round rather than after.

    The confirm queues used not to refuse a round and did not need to: the
    checks inside decline for want of what they ask, so an auditor who ran
    before settling got a screen of NOT_RUN. This is what the warning is built
    from, so the choice - settle first, or run now and settle from the findings
    - is made knowing what is outstanding.
    """
    from ..investigation.pending import what_is_pending

    await _require_case(session, case_id)
    found = await what_is_pending(session, case_id)
    return S.PendingOut(
        items=[
            S.OutstandingOut(
                kind=item.kind.value,
                label=item.label,
                waiting=item.waiting,
                unlocks=item.unlocks,
                settled_on=item.settled_on,
                settle_at=item.settle_at.value,
                blocks_the_round=item.blocks_the_round,
            )
            for item in found.items
        ],
        waiting=found.waiting,
        may_run=found.may_run,
        settled=found.settled,
    )


@router.post("/rounds", response_model=S.RoundSummary, status_code=http_status.HTTP_201_CREATED)
async def run_investigation_round(
    case_id: uuid.UUID, payload: S.RunRoundRequest, session: AsyncSession = Depends(get_session)
):
    """Runs a round over whatever data is present, then adds the AI and
    regulatory layers on top of the completed deterministic result."""
    from ..investigation.orchestrator import RoundLimitReached, run_round

    case = await _require_case(session, case_id)

    # One refusal and no more. A worksheet nobody has named is parsed into
    # nothing, so there is no population for a check to run over or to decline
    # about - a round that skipped it would report a clean analysis of part of
    # the pack, and the part it left out is invisible in every number.
    #
    # The reading queues used not to refuse either, and did not need to: the
    # checks inside decline for want of what they ask. They are what /pending
    # reports and the warning is built from, and the auditor decides.
    from ..investigation.pending import what_is_pending

    outstanding = await what_is_pending(session, case_id)
    if outstanding.blocking:
        stopped = outstanding.blocking[0]
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"{stopped.waiting} worksheet(s) are waiting for you to confirm what they are. "
                f"{stopped.label.split(': ', 1)[-1]}. Confirm or set them aside before running "
                f"the analysis."
            ),
        )

    trigger = (
        RoundTrigger(payload.trigger) if payload.trigger in RoundTrigger.__members__ else RoundTrigger.INITIAL
    )
    # The screen polls this while the round runs. Started before the first
    # phase so a poll that arrives immediately sees work rather than nothing.
    progress.begin(case_id)
    #: Bound inside the try, and read in the finally to store the timings on
    #: it. Named here so the finally can tell "the round never got made" from
    #: "the round is made and this failed later".
    round_: InvestigationRound | None = None
    try:
        # The bank's credit side is read first, because rule 22's comparison is
        # drawn by the checks below and reads what the deposits were read as.
        # Read afterwards, a first round's comparison found every credit unread
        # and could not say even what the proposed readings would show. On its
        # own session and committed, like every reading pass.
        llm, sink = build_traced_llm_service()
        progress.step(case_id, "deposits", "Reading the bank deposits")
        await hypothesis_service.read_deposits(case_id, llm)
        # The chart, for the same reason: a books comparison held for want of
        # confirmed roles names what it waits on and draws itself on the
        # proposals, and there are none until something has read the accounts.
        progress.step(case_id, "accounts", "Reading what each account is for")
        await account_roles.read_before_round(case_id, llm)
        # And the suppliers, where there are customs declarations to look for:
        # the matching held for want of agreed answers says what the proposals
        # would show, and there are none until something has read them.
        progress.step(case_id, "suppliers", "Reading which suppliers sell goods from abroad")
        await import_suppliers.read_before_round(case_id, llm)

        progress.step(case_id, "rules", "Running the validation rules and reconciling the registers")
        try:
            round_ = await run_round(session, case_id, trigger=trigger, on_proposals=payload.on_proposals)
        except RoundLimitReached as limit:
            # Refused rather than silently created. "We still do not know" is a
            # real audit outcome, and a third round would let it be spent
            # instead of recorded.
            raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(limit)) from limit

        # The deterministic half is safe here, before a single model is called.
        #
        # This whole route used to be one transaction, so a failure anywhere
        # below - or a request the platform killed for running too long, which
        # is what actually happened - took the rules, the reconciliations and
        # the flags down with it. Those cost seconds and are the half an
        # auditor can act on without any model at all, and there was never a
        # reason for them to depend on the half that takes minutes.
        await session.commit()

        await service.enrich_round(session, case_id, round_, llm, sink, case.case_number)
        # And again, for the same reason: explaining every finding and
        # establishing its regulatory basis is model work that has now been
        # paid for, and the reading below is a great deal more of it.
        await session.commit()

        # Everything that reads rather than measures, in the same round. It used
        # to sit behind its own button on the Investigation screen, which meant
        # an auditor who ran a round and read the result had been shown the
        # deterministic half and nothing else - and a "Clear analysis" deleted
        # the regulatory sweep with no way left to rebuild it.
        #
        # Not wrapped in a catch, because the thing worth catching does not
        # raise: opening the questions is arithmetic and always happens, and a
        # pass that could reach no model records what it could not do rather
        # than failing. What is left to raise is the kind of failure the round
        # should fail on, which is how the step above already behaves.
        await _read_beyond_the_checks(session, case, round_.round_number, llm, deposits_read=True)

        progress.step(case_id, "finalise", "Recording the result on the case")
        await services.advance_status(
            session,
            case,
            "PLANNING_COMPLETED" if round_.trigger is RoundTrigger.PLANNING else "ROUND_COMPLETED",
        )
        # Stopped and stored here rather than only in the finally, because the
        # response below is built from the round and a finally runs after it.
        # Recorded there alone, every round would report its own timings as
        # empty to the screen that just waited eight minutes for them.
        #
        # Both calls are safe to repeat: the stamp is taken once, so the finally
        # recomputes the same durations rather than stretching the last phase
        # over the time in between.
        progress.finish(case_id)
        round_.phase_seconds = progress.elapsed(case_id)
        return S.RoundSummary.model_validate(round_, from_attributes=True)
    finally:
        # In a finally: a round that failed must stop the screen waiting for it
        # just as surely as one that succeeded.
        progress.finish(case_id)
        # And the durations onto the round, now that the last phase is closed.
        #
        # Guarded, because this is the one place in the round that exists only
        # to describe it. A round is eight minutes of work an auditor is
        # waiting on, and losing it to a failure while recording how long it
        # took would be the instrument destroying the thing it measures. The
        # timings are worth having and worth nothing by comparison, so they are
        # dropped rather than raised - and the type is logged, never the
        # message, which can quote a connection string back.
        if round_ is not None:
            try:
                round_.phase_seconds = progress.elapsed(case_id)
                # Committed here rather than left to the dependency, because
                # the dependency only commits when the request succeeded - and
                # a round that failed is the one whose timings somebody
                # actually wants. "It stopped after ten minutes" and "it spent
                # eight of them screening the corpus" are different facts, and
                # only the second says what to do about it. Writing them was
                # already free of everything else: the round itself committed
                # phases ago.
                await session.commit()
            except Exception as unmeasured:  # noqa: BLE001 - see above
                logger.warning(
                    "round_phases_unrecorded case=%s failure=%s",
                    case_id,
                    type(unmeasured).__name__,
                )


@router.delete("/rounds", response_model=dict)
async def clear_investigation(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict:
    """Clears every conclusion drawn about this case, keeping the documents.

    The rounds, the flags, the findings, the outcome, the report and the
    model's own runs all go; the attached workbooks and the status history
    stay, so the case can be analysed again without being re-assembled.
    """
    case = await _require_case(session, case_id)
    summary = await reset.clear_analysis(session, case)
    # A round in flight would otherwise leave the screen waiting on progress
    # for work whose results have just been deleted.
    progress.finish(case_id)
    return summary.as_dict()


@router.get("/rounds/progress")
async def read_round_progress(case_id: uuid.UUID) -> dict:
    """What the round running for this case is doing, if one is.

    Deliberately does not touch the database: it is polled every second while a
    round holds a session open, and a query here would queue behind it.
    """
    return progress.read(case_id)


# ------------------------------------------------- the investigative agent
@router.get("/agent", response_model=S.InvestigatorView)
async def read_investigation(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    """The latest investigation of a round, and what it produced."""
    await _require_case(session, case_id)
    return await agent_service.view(session, case_id, round)


@router.post("/agent", response_model=S.AgentRunOut, status_code=http_status.HTTP_201_CREATED)
async def run_investigation(
    case_id: uuid.UUID,
    payload: S.RunInvestigationBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Investigates the anomalies a round measured.

    Explicit rather than automatic. Every round would otherwise carry a run
    whether or not anyone wanted one, and while the model's behaviour on real
    cases is unverified that is a cost paid without a decision being made.

    The pipeline never concludes the audit. It produces findings the auditor
    decides on, and a decision is the only thing that reaches a report.
    """
    payload.actor = actor  # the caller's claim is not evidence
    case = await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    # The corpus, restricted to the versions that governed this case's period.
    # Passed in rather than looked up inside the pipeline, so the investigator
    # still depends on the port and not on there being a corpus at all.
    regulation = await rag_source.build(
        session,
        llm,
        period_start=case.tax_period_from,
        period_end=case.tax_period_to,
        case_id=case.case_number,
    )
    run, error = await agent_service.investigate(
        session,
        case_id,
        payload.round_number,
        llm,
        regulation=regulation,
        actor=payload.actor,
    )
    if run is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=error or "Nothing to investigate.",
        )
    await session.commit()
    return run


@router.patch("/agent/findings/{finding_id}", response_model=S.AgentFindingOut)
async def review_agent_finding(
    case_id: uuid.UUID,
    finding_id: uuid.UUID,
    payload: S.AgentFindingUpdate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Sets an agent finding aside, or brings it back.

    Never deletes it. What the investigation looked at and what the auditor
    rejected is part of the file, and a panel that loses its rejects cannot be
    reviewed afterwards.
    """
    payload.dismissed_by = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    finding = await agent_service.dismiss(session, finding_id, payload)
    if finding is None or finding.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Finding not found.")

    await service.record_event(
        session,
        case_id=case_id,
        round_number=finding.round_number,
        event_type=EventType.AGENT_FINDING_REVIEWED,
        title=f"{finding.title} {'set aside' if payload.dismissed else 'restored'}",
        detail={"finding_id": str(finding.id), "dismissed": payload.dismissed},
        actor=actor,
    )
    await session.commit()
    return agent_service._finding_out(finding)


# ------------------------------------------------------------- investigation
@router.get("/hypotheses", response_model=S.InvestigationView)
async def read_hypotheses(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    """Every question the investigation is working, worst first."""
    await _require_case(session, case_id)
    return await hypothesis_service.view(session, case_id, round)


@router.post("/hypotheses/run", response_model=S.InvestigationView, status_code=http_status.HTTP_201_CREATED)
async def run_investigation_pass(
    case_id: uuid.UUID,
    payload: S.RunInvestigationPass,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Opens every question the arithmetic raises, then works what it can.

    Explicit rather than automatic, for the same reason the older agent run is:
    every round would otherwise carry a pass whether or not anyone wanted one.

    The two halves fail independently and that is deliberate. Opening the
    questions is arithmetic and always happens; working them needs a model, and
    where none answers the questions are still on the file with their evidence,
    saying plainly that nothing has been asked of them.
    """
    payload.actor = actor  # the caller's claim is not evidence
    case = await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    regulation = await rag_source.build(
        session,
        llm,
        period_start=case.tax_period_from,
        period_end=case.tax_period_to,
        case_id=case.case_number,
    )
    panel, error = await hypothesis_service.investigate(
        session,
        case_id,
        payload.round_number,
        llm,
        regulation=regulation,
        actor=payload.actor,
    )
    if panel is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=error or "Nothing to investigate.",
        )
    await session.commit()
    return panel


@router.post(
    "/hypotheses",
    response_model=S.HypothesisOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def raise_hypothesis(
    case_id: uuid.UUID,
    payload: S.RaiseHypothesisBody,
    actor: Actor,
    round: int | None = RoundParam,
    session: AsyncSession = Depends(get_session),
):
    """The auditor opening a question themselves, against no rule at all."""
    payload.actor = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    record = await hypothesis_service.raise_one(session, case_id, round, payload)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A question needs a statement of what is being asked.",
        )

    await service.record_event(
        session,
        case_id=case_id,
        round_number=record.opened_round if record.round_id is not None else None,
        event_type=EventType.INVESTIGATION_RUN,
        title=f"Question raised: {record.signal_statement[:120]}",
        detail={"hypothesis_id": str(record.id), "origin": record.origin.value},
        actor=actor,
    )
    await session.commit()
    return hypothesis_service._out(record, [])


@router.post("/hypotheses/{hypothesis_id}/decision", response_model=S.HypothesisOut)
async def decide_hypothesis(
    case_id: uuid.UUID,
    hypothesis_id: uuid.UUID,
    payload: S.HypothesisDecisionBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor settling a question. The only route to CONFIRMED.

    A refused move is a 409 rather than a silent no-op: the auditor asked for
    something the lifecycle does not allow, and they are entitled to be told
    which rule stopped them rather than watching the screen not change.
    """
    payload.actor = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    record, reason = await hypothesis_service.decide(session, case_id, hypothesis_id, payload)
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=reason)
    if record.state is not payload.state:
        await session.commit()  # the refusal is recorded on the history
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)

    await service.record_event(
        session,
        case_id=case_id,
        round_number=record.opened_round if record.round_id is not None else None,
        event_type=EventType.AGENT_FINDING_REVIEWED,
        title=f"Question {record.state.value.lower()}: {record.signal_statement[:100]}",
        detail={
            "hypothesis_id": str(record.id),
            "state": record.state.value,
            "reason": payload.reason,
        },
        actor=actor,
    )
    await session.commit()
    return hypothesis_service._out(record, [])


# ---------------------------------------------------- case-aware conversation
@router.get("/chat", response_model=S.ChatView)
async def read_chat(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The conversation so far, and what is worth asking of this case."""
    await _require_case(session, case_id)
    return await chat_service.view(session, case_id)


@router.post("/chat", response_model=S.ChatView, status_code=http_status.HTTP_201_CREATED)
async def ask_about_case(
    case_id: uuid.UUID, payload: S.AskBody, session: AsyncSession = Depends(get_session)
):
    """Answers a question about this case, from this case.

    Read-only. Nothing asked here changes the case: a conversation that can
    dismiss a flag is one that can dismiss a flag by accident, and the trail
    would record it as the auditor's own act.
    """
    await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    view = await chat_service.ask(session, case_id, payload, llm)
    if view is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    await session.commit()
    return view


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
    limit: int = Query(200, ge=1, le=5000),
    session: AsyncSession = Depends(get_session),
):
    await _require_case(session, case_id)
    return await service.rule_exceptions(session, case_id, round, rule_code, limit=limit)


@router.get("/documents/mappings", response_model=S.MappingWorkView)
async def read_mappings(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Sheets with a column binding an auditor still has to settle.

    A sheet the mapper resolved on its own is not listed - only counted. What
    needs a person is a header that matched two canonical fields, or a required
    one that matched none, and nothing is analysed on either until it is
    settled.
    """
    await _require_case(session, case_id)
    return await mappings.pending(session, case_id)


@router.post("/documents/mappings/{sheet_id}", response_model=S.SheetMappingOut)
async def confirm_mapping(
    case_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: S.MappingConfirmation,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records the auditor's choice of column, and remembers the layout.

    Remembered only once nothing is left open, keyed on a hash of the header
    row - so the same export resolves itself next quarter, and a layout that
    has changed misses the hash and comes back to be confirmed.
    """
    payload.confirmed_by = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    settled = await mappings.confirm(session, case_id, sheet_id, payload)
    if settled is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="No such sheet on this case, or it carries no column mapping.",
        )
    await session.commit()
    return settled


@router.get("/documents/account-roles", response_model=S.AccountRoleWorkView)
async def read_account_roles(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every account of the taxpayer's chart, with a role proposed for any that has none.

    This is the gate. Nothing a model reads out of a chart of accounts reaches
    a reconciliation until an auditor has looked at this list and confirmed it,
    and the checks that read the books decline until they have.

    Opening the screen is what triggers the reading, as it is for the ask
    review: GET is not normally expected to have a side effect, but the
    alternative is a review screen with nothing on it and a button to fill it,
    which is a worse version of the same trip. Accounts already confirmed - on
    this case or on an earlier one for the same taxpayer - cost nothing here,
    which is what makes remembering worth doing.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    view = await account_roles.work_view(
        session, case_id, agent=AccountRoleAgent(llm), case_number=case.case_number
    )
    await session.commit()
    return view


@router.post("/documents/account-roles", response_model=S.AccountRoleWorkView)
async def confirm_account_roles(
    case_id: uuid.UUID,
    payload: S.ConfirmAccountRolesBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records what the auditor settled, and remembers it for this taxpayer.

    Remembered against the account's name as well as its code, so the next case
    for the same taxpayer inherits the decision while an account that has been
    renamed under the same code comes back to be looked at - which is the case
    worth being strict about, because a rename usually means the account now
    holds something else.

    Through ``classification_service`` rather than straight to
    ``account_roles.confirm``, because settling an account is two writes and
    this route was doing one: the role went where the rules read it, and the
    reading it answers was left outstanding. The rules were right either way and
    the screens were not - every count of what is waiting is taken from the
    readings - so an auditor could settle the whole chart and watch the card,
    the chip, the tab badge and the pre-flight all go on asking for it.
    """
    await _require_case(session, case_id)
    payload.confirmed_by = actor  # the caller's claim is not evidence
    try:
        await classification_service.name_roles(session, case_id, dict(payload.choices), by=actor)
    except ValueError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    view = await account_roles.work_view(session, case_id)
    await session.commit()
    return view


@router.get("/exceptions", response_model=S.ExceptionLogView)
async def read_exception_log(
    case_id: uuid.UUID,
    phase: int | None = Query(
        None,
        ge=1,
        le=2,
        description=(
            "1 validates each document on its own; 2 reconciles documents against each other. Omit for both."
        ),
    ),
    rerun: bool = Query(True, description="Re-run the rules before answering."),
    session: AsyncSession = Depends(get_session),
):
    """The rulebook's view of this case: what fired, what passed, what cannot run.

    Scoped by phase so re-running validation on a new upload cannot withdraw a
    reconciliation finding that simply was not re-tested.
    """
    await _require_case(session, case_id)
    return await service.exception_log(session, case_id, phase=phase, rerun=rerun)


@router.patch("/issues/{key:path}", response_model=S.ConsolidatedIssueOut)
async def decide_issue(
    case_id: uuid.UUID,
    key: str,
    payload: S.IssueDecision,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records one decision against a whole issue, and every transaction under it.

    Accepting seventy-eight rows one at a time is data entry, not review, and
    the reason recorded would be the same seventy-eight times. The judgement is
    about the cause; it is written to each exception the cause covers, so the
    log stays the record and a re-run still preserves it row by row.
    """
    payload.owner = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    decided = await service.decide_issue(session, case_id, key, payload)
    if decided is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="No such issue on this case. It may have been resolved by a re-run.",
        )
    await session.commit()
    return decided


@router.patch("/exceptions/{exception_id}", response_model=S.SpecExceptionOut)
async def decide_exception(
    case_id: uuid.UUID,
    exception_id: uuid.UUID,
    payload: S.ExceptionUpdate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records what the auditor decided about one exception.

    The only writable half of the log. Everything else on the row is recomputed
    from the rules on the next run, so a decision recorded here is the one thing
    a re-run must preserve.
    """
    payload.owner = actor  # the caller's claim is not evidence
    decided = await service.decide_exception(session, case_id, exception_id, payload)
    if decided is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="No such exception on this case.",
        )
    await session.commit()
    return decided


@router.get("/reconciliation", response_model=S.ReconciliationView)
async def read_reconciliation(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
):
    await _require_case(session, case_id)
    return await service.reconciliation_view(session, case_id, round)


@router.get(
    "/reconciliation/{kind}/{figure}",
    response_model=S.BreakdownOut,
)
async def read_reconciliation_breakdown(
    case_id: uuid.UUID,
    kind: ReconciliationKind,
    figure: Figure,
    round: int | None = RoundParam,
    session: AsyncSession = Depends(get_session),
):
    """What one figure on the reconciliation screen is made of.

    A difference an auditor cannot open is a difference they cannot work, and
    the four figures of a bridge are opened in four different ways - boxes on a
    form, a population of lines, the reconciling items, or nothing at all.
    """
    await _require_case(session, case_id)
    round_ = await service.resolve_round(session, case_id, round)
    if round_ is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="No investigation round has been run against this case.",
        )
    found = await breakdown.figure_breakdown(session, round_, kind, figure)
    if found is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="This round did not build that reconciliation.",
        )
    return S.BreakdownOut(
        kind=found.kind,
        figure=found.figure.value,
        label=found.label,
        amount=found.amount,
        source=found.source.value,
        basis=found.basis,
        lines=[S.BreakdownLineOut.model_validate(line, from_attributes=True) for line in found.lines],
        line_count=found.line_count,
        line_total=found.line_total,
        boxes=[S.BreakdownBoxOut.model_validate(box, from_attributes=True) for box in found.boxes],
        items=[S.BreakdownItemOut.model_validate(item, from_attributes=True) for item in found.items],
    )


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


@router.post("/regulatory/sweep")
async def run_regulatory_sweep(
    case_id: uuid.UUID,
    documents: str = Query("", description="Comma-separated document codes. Omit to sweep all."),
    articles: str = Query("", description="Comma-separated article numbers, to re-run a subset."),
    session: AsyncSession = Depends(get_session),
):
    """Work the corpus against this case's file, article by article.

    The rules ask whether the figures hold. This asks what each provision
    demands of the file - and where the answer turns on what the transactions
    *are*, reads their descriptions rather than their arithmetic. It is an
    explicit act rather than part of a round because it costs a model call per
    article and then per batch of lines.
    """
    await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    numbers = tuple(int(part) for part in articles.replace(" ", "").split(",") if part.isdigit())
    codes = tuple(part.strip().upper() for part in documents.split(",") if part.strip())
    try:
        return await sweep_service.run(session, llm, case_id, document_codes=codes, only_articles=numbers)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error


class ReceiptLabelBody(S.Model):
    """The auditor's own answer for one wording."""

    label: str
    reason: str = ""
    #: Which of rule 22's exclusions takes it out, where the label is an
    #: exclusion. Omitted leaves whatever heading is already there; an empty
    #: string clears it, which is how an auditor says "out, but under none of
    #: these" - a real answer, and the one that keeps the list honest.
    excluded_under: str | None = None
    #: Which business it was a supply of, where the label is a supply - in the
    #: course of the taxpayer's trade or outside it. Omitted leaves whatever is
    #: already there; an empty string says the auditor cannot tell.
    engaged_under: str | None = None


class ReceiptConfirmBody(S.Model):
    """Which readings the auditor is agreeing to."""

    keys: list[str]


class ReceiptPartBody(S.Model):
    """One part of a credit, as the auditor places it."""

    #: As written. Read as an exact decimal; a figure that is not one is
    #: refused rather than rounded into one.
    amount: str
    label: str
    excluded_under: str = ""
    engaged_under: str = ""
    #: The account a part claimed as a transfer between the taxpayer's own
    #: accounts came from, checked as a reading's is.
    account_reference: str = ""
    reason: str = ""


class ReceiptPartsBody(S.Model):
    """The whole of one credit, in parts."""

    parts: list[ReceiptPartBody]


class BankAccountBody(S.Model):
    """An account the auditor is establishing as the taxpayer's."""

    reference: str
    label: str = ""


@router.get("/receipts")
async def read_receipts(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """What each distinct bank wording was read as, for the auditor to settle.

    The comparisons that use it wait on this, so it is the screen that unblocks
    rule 22 rather than a report of something already decided.

    Opening the screen is still what triggers the reading, as it is for the
    account roles - a review screen with nothing on it and a button to fill it
    is a worse version of the same trip - but the reading is its own call now,
    so this one answers from what is stored and the screen can draw while the
    model works.
    """
    await _require_case(session, case_id)
    try:
        return await receipts_service.view(session, case_id)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error


@router.post("/receipts/read")
async def read_deposit_wordings(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Reads whatever deposit wordings nobody has answered, and returns the view.

    The same split as the purchases, for the same reason: a screen that cannot
    draw until a model answers is a screen that looks empty while it works.
    """
    await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    try:
        # Not fatal, and not silent. Whatever came of it - including no model
        # at all - is on the timeline, and the view carries it to the screen.
        await receipts_service.run(session, llm, case_id)
        view = await receipts_service.view(session, case_id)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    await session.commit()
    return view


@router.post("/receipts/confirm")
async def confirm_receipts(
    case_id: uuid.UUID,
    payload: ReceiptConfirmBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Agrees a set of readings. Nothing counts in a comparison until this."""
    case = await _require_case(session, case_id)
    changed = await receipts.confirm(
        session,
        case.taxpayer_id,
        receipts.RECEIPT_QUESTION_KEY,
        payload.keys,
        by=actor,
    )
    await session.commit()
    return {"confirmed": changed}


#: Why an answer about a wording is refused. Only ever this now: a wording no
#: model read is answered by the auditor, so the one thing left to refuse is a
#: wording nothing on this case carries.
_NOT_ON_THIS_CASE = "That wording is not on any document of this case."


@router.post("/receipts/{key}/label")
async def relabel_receipt(
    case_id: uuid.UUID,
    key: str,
    payload: ReceiptLabelBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor disagreeing with a reading, which is why it is shown."""
    case = await _require_case(session, case_id)
    try:
        label = Label(payload.label.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{payload.label!r} is not one of {', '.join(item.value for item in Label)}.",
        ) from error
    # Refused rather than dropped. A name outside the declared list is dropped
    # when a model supplies it, because nothing a model invents survives; an
    # auditor typing one has made a mistake worth telling them about, and
    # silently storing nothing would leave their deduction under no heading.
    under = payload.excluded_under
    if under is not None:
        under = under.strip().upper()
        if under and under not in receipts.RECEIPT_QUESTION.keys:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"{payload.excluded_under!r} is not one of {', '.join(receipts.RECEIPT_QUESTION.keys)}.",
            )
    # The same refusal on the other side of the answer.
    limb = payload.engaged_under
    if limb is not None:
        limb = limb.strip().upper()
        if limb and limb not in receipts.RECEIPT_QUESTION.limb_keys:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"{payload.engaged_under!r} is not one of {', '.join(receipts.RECEIPT_QUESTION.limb_keys)}.",
            )
    row = await receipts.relabel(
        session,
        case.taxpayer_id,
        receipts.RECEIPT_QUESTION_KEY,
        key,
        label,
        by=actor,
        reason=payload.reason.strip(),
        disqualifier=under,
        engaged_under=limb,
    )
    if row is None:
        # No model read it. The auditor's answer is the reading, provided the
        # wording is one this case's statements actually carry.
        wording = receipts.find(await receipts_service.wordings(session, case_id), key)
        if wording is None:
            raise HTTPException(http_status.HTTP_404_NOT_FOUND, _NOT_ON_THIS_CASE)
        row = await receipts.answer(
            session,
            case.taxpayer_id,
            receipts.RECEIPT_QUESTION_KEY,
            wording,
            label,
            by=actor,
            reason=payload.reason.strip(),
            disqualifier=under,
            engaged_under=limb,
        )
    await session.commit()
    return {
        "key": key,
        "label": row.label,
        "excluded_under": row.disqualifier,
        "engaged_under": row.engaged_under,
        "confirmed": row.confirmed,
    }


@router.get("/receipts/{key}/lines")
async def read_receipt_lines(case_id: uuid.UUID, key: str, session: AsyncSession = Depends(get_session)):
    """The credits carrying one wording, each with any division the auditor made.

    A reading answers for every line carrying the words; this is where one line
    is answered on its own, because one credit can be two things its words do
    not separate.
    """
    await _require_case(session, case_id)
    return await receipts_service.lines_of(session, case_id, key)


@router.put("/receipts/lines/{line_id}/parts")
async def divide_receipt_line(
    case_id: uuid.UUID,
    line_id: uuid.UUID,
    payload: ReceiptPartsBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Divides one credit into parts the comparison places one by one.

    Refused, in words, where the parts are not positive amounts in riyals and
    halalas, where an answer names an exclusion or a business the question
    does not state, and where they do not add to the credit exactly.
    """
    from decimal import Decimal, InvalidOperation

    await _require_case(session, case_id)
    line = await line_parts.credit(session, case_id, line_id)
    if line is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND, "That line is not a credit on this case's statements."
        )
    parts: list[line_parts.Part] = []
    for number, item in enumerate(payload.parts, start=1):
        try:
            label = Label(item.label.strip().upper())
        except ValueError as error:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Part {number}: {item.label!r} is not one of {', '.join(choice.value for choice in Label)}.",
            ) from error
        try:
            amount = Decimal(item.amount.strip().replace(",", ""))
        except (InvalidOperation, AttributeError) as error:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY, f"Part {number}: {item.amount!r} is not an amount."
            ) from error
        if not amount.is_finite():
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY, f"Part {number}: {item.amount!r} is not an amount."
            )
        parts.append(
            line_parts.Part(
                amount=amount,
                label=label,
                disqualifier=item.excluded_under,
                engaged_under=item.engaged_under,
                account_reference=item.account_reference,
                reason=item.reason,
            )
        )
    try:
        rows = await line_parts.divide(session, case_id, line, parts, actor=actor)
    except line_parts.Refused as error:
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    await session.commit()
    return receipts_service.line_out(line, rows)


@router.delete("/receipts/lines/{line_id}/parts")
async def undivide_receipt_line(
    case_id: uuid.UUID, line_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    """Puts a credit back under the reading of its wording."""
    await _require_case(session, case_id)
    cleared = await line_parts.undivide(session, case_id, line_id)
    await session.commit()
    return {"cleared": cleared}


@router.get("/readings", response_model=S.ReadingsView)
async def read_readings(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The rules settled by reading, with the provision behind each.

    Answers from what is stored and calls no model - it is drawn on every open
    of the tab, and a catalogue that cost a model call is one nobody can afford
    to show.

    Each rule's outstanding count comes from the service that owns the queue,
    which is the same figure the tab badge and the section chip are drawn from,
    so the number an auditor is told about and the number they find when they
    arrive cannot disagree.
    """
    await _require_case(session, case_id)
    return S.ReadingsView(
        rules=await readings_service.view(session, case_id),
        # Beside them and not among them. It is the question five of them stand
        # behind, and it is not a rule of the schedule.
        classification=await readings_service.classification_view(session, case_id),
        # Rules 24 and 26's questions, of the declarations neither can take.
        # Only where the case holds some.
        unstated_imports=await readings_service.unstated_imports_view(session, case_id),
    )


class ReadingLabelBody(S.Model):
    """The auditor's own answer for one wording, on any reading."""

    key: str
    label: str
    reason: str = ""


async def _asking(session, case_id: uuid.UUID, number: str, key: str):
    """The question rule `number` asks under `key`, and the rows it reads.

    Both halves, because the same question is put to three different
    populations: rule 15 asks about restricted input tax on the purchase
    register, and rules 24 and 26 ask it again of the two import regimes. The
    readings are shared - one answer per wording, whichever rule wanted it -
    while the rows are not.
    """
    cards = readings_service.cards()
    rule = next((r for r in cards if r.number == str(number)), None)
    question = next((q for q in rule.questions if q.key == key), None) if rule is not None else None
    if question is None or question.population is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"Rule {number} asks no question under {key!r} that this screen settles.",
        )
    # Which criteria the key stands for: the one lookup every surface uses.
    return question, await readings_service.criteria_for(session, case_id, key)


@router.get("/readings/{number}/{key}")
async def read_one_reading(
    case_id: uuid.UUID, number: str, key: str, session: AsyncSession = Depends(get_session)
):
    """Every distinct wording this rule's rows carry, and what each was read as.

    Answers from what is stored and calls no model, for the reason the
    purchases route does: a screen that cannot draw until a model answers is a
    screen that looks empty while it works, and a slow reading and an empty
    queue then look identical.
    """
    await _require_case(session, case_id)
    question, criteria = await _asking(session, case_id, number, key)
    try:
        return await reading_service.view(session, case_id, criteria, question.population)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error


@router.post("/readings/{number}/{key}/read")
async def ask_for_one_reading(
    case_id: uuid.UUID, number: str, key: str, session: AsyncSession = Depends(get_session)
):
    """Reads whatever wordings nobody has answered, and returns the view.

    Cheap to call twice: a wording that already carries an answer is not
    re-read, so a second open reads nothing.

    The run's own outcome rides back with the view. It always existed and never
    left this function: the caller got the readings and no word about the
    attempt, so a register that could not be read and one nobody had asked
    about drew the same empty screen - "Not yet read", 78 transactions, and
    nothing to say whether a model had answered badly, answered not at all, or
    never been called. Three faults in three different places, and the screen
    reported them identically.
    """
    await _require_case(session, case_id)
    rule, asked = _question_of(number, key)
    if asked.population is None:
        # Not an error, and it used to be a 404. Rule 22's two questions are
        # read by a service of their own, and the populations block asks every
        # question's rows to be read without knowing which - so the refusal
        # arrived on the card as "Rule 22 asks no question under 'RULE-22'",
        # directly under the card that had just stated the question, while the
        # panel below it had read all five wordings. Worse than the wrong
        # sentence: the caller stopped on the error and never reloaded, so the
        # populations stayed frozen at the snapshot taken before any reading
        # existed - "Not yet read", seventy-eight transactions - for the rest of
        # the session.
        return {
            "reading": {
                "outcome": reading_service.Outcome.NOTHING_TO_READ.value,
                "reason": (
                    f"Rule {rule.number}'s {asked.asking[:1].lower()}{asked.asking[1:]} is read by a "
                    "service of its own, on the panel below. There is nothing for this route to do."
                ),
                "read": 0,
                "outstanding": 0,
            },
            "refines": False,
        }
    question, criteria = await _asking(session, case_id, number, key)
    llm, _ = build_traced_llm_service()
    try:
        outcome = await reading_service.run(session, llm, case_id, criteria, question.population)
        view = await reading_service.view(session, case_id, criteria, question.population)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    await session.commit()
    view["reading"] = {
        "outcome": str(outcome.get("outcome", "")),
        "reason": str(outcome.get("reason", "")),
        "read": int(outcome.get("read", 0) or 0),
        "outstanding": int(outcome.get("outstanding", 0) or 0),
    }
    # Whether a second pass would find anything to do, so the caller knows to
    # make it rather than guessing from the question key.
    view["refines"] = key == DEDUCTIBILITY_QUESTION_KEY
    return view


@router.post("/readings/{number}/{key}/kinds")
async def ask_for_one_subdivision(
    case_id: uuid.UUID, number: str, key: str, session: AsyncSession = Depends(get_session)
):
    """Limb (g), divided into the kinds its rows fall into.

    Its own request, and that is the whole point of it. It ran inline at the end
    of the reading above, which meant the seven limb groups - complete the
    moment that reading answered, and the thing the auditor is actually waiting
    for - sat behind a second model pass that only subdivides one of them.
    Nobody saw an Article 50 answer until a question about gifts had also been
    answered, and on a register whose replies overrun that is minutes of
    watching "Not yet read" for work that was already done.

    So: the reading returns, the limbs draw, and this refines (g) underneath
    them. A caller that never makes this request gets the same seven groups it
    always did, with (g) undivided - which is what the screen showed before the
    kinds existed and is a coherent answer, not a broken one.

    It reads second because it can only read second: which lines are (g) is not
    known until the first reading has said so.
    """
    await _require_case(session, case_id)
    question, criteria = await _asking(session, case_id, number, key)
    if key != DEDUCTIBILITY_QUESTION_KEY:
        # Not an error. Only rule 15's question has a limb that collects, and a
        # caller that asks anyway should get "nothing to divide" rather than a
        # 404 it has to special-case.
        return {
            "ran": False,
            "outcome": reading_service.Outcome.NOTHING_TO_READ.value,
            "read": 0,
            "wordings": 0,
            "reason": f"Rule {number} asks no question with a limb that collects.",
        }
    llm, _ = build_traced_llm_service()
    try:
        outcome = await reading_service.sub_read(session, llm, case_id, criteria, question.population)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    await session.commit()
    return outcome


@router.post("/readings/{number}/{key}/confirm")
async def confirm_one_reading(
    case_id: uuid.UUID,
    number: str,
    key: str,
    payload: ReceiptConfirmBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Agrees a set of readings. Nothing counts in the check until this.

    Filed by question rather than by rule, so a wording agreed under rule 15 is
    agreed for rule 24 too. That is the point of one reading per wording: the
    same words put the same question, and answering it twice is two chances to
    answer it differently.
    """
    case = await _require_case(session, case_id)
    await _asking(session, case_id, number, key)
    changed = await receipts.confirm(session, case.taxpayer_id, key, payload.keys, by=actor)
    await session.commit()
    return {"confirmed": changed}


@router.post("/readings/{number}/{key}/label")
async def relabel_one_reading(
    case_id: uuid.UUID,
    number: str,
    key: str,
    payload: ReadingLabelBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor disagreeing with a reading, which is why it is shown.

    The wording's key travels in the body rather than the path: a fingerprint
    is the description with its whitespace collapsed and its case folded, so it
    carries spaces, slashes and whatever else the file wrote.
    """
    case = await _require_case(session, case_id)
    question, _ = await _asking(session, case_id, number, key)
    try:
        label = Label(payload.label.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{payload.label!r} is not one of {', '.join(item.value for item in Label)}.",
        ) from error
    row = await receipts.relabel(
        session, case.taxpayer_id, key, payload.key, label, by=actor, reason=payload.reason.strip()
    )
    if row is None:
        wording = receipts.find(
            await reading_service.wordings(session, case_id, question.population), payload.key
        )
        if wording is None:
            raise HTTPException(http_status.HTTP_404_NOT_FOUND, _NOT_ON_THIS_CASE)
        row = await receipts.answer(
            session, case.taxpayer_id, key, wording, label, by=actor, reason=payload.reason.strip()
        )
    await session.commit()
    return {"key": payload.key, "label": row.label, "confirmed": row.confirmed}


# ------------------------------------------ readings, grouped into populations
#
# The second act. The routes above settle what a description means, one wording
# at a time; these are where an auditor decides what to do about the population
# those readings make - and where a row is taken out of that decision without
# the reading being argued with.


def _question_of(number: str, key: str):
    """The rule and the question it asks under `key`, whatever its population.

    Deliberately not :func:`_asking`. That one refuses a question with no
    population because it goes on to run the generic reading service over it,
    and rule 22's two questions have services of their own. A group is a group
    whichever service produced it.
    """
    # The two cards that are not the schedule's rules are found by their codes.
    # Everything downstream treats them and the rules alike - all hold
    # questions with populations - so one lookup serves all of them, and a card
    # does not need a second set of routes to be worked through.
    cards = readings_service.cards()
    rule = next((r for r in cards if r.number == str(number)), None)
    question = next((q for q in rule.questions if q.key == key), None) if rule is not None else None
    if rule is None or question is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"Rule {number} asks no question under {key!r}.",
        )
    return rule, question


async def _groups_of(session, case_id: uuid.UUID, key: str, question):
    """Every group of one question, from whichever service owns its rows."""
    if key == receipts.RECEIPT_QUESTION_KEY:
        return await receipts_service.groups(session, case_id)
    if key == counterparty.COUNTERPARTY_QUESTION_KEY:
        return await counterparty.groups(session, case_id)
    if key == classification.ACCOUNT_ROLE_QUESTION_KEY:
        # Its headings are not its answers - forty-one roles grouped into the nine
        # comparisons that read them - so it hands the grouper what only it knows
        # rather than the grouper growing a branch for it.
        return await classification_service.groups(session, case_id)
    criteria = await readings_service.criteria_for(session, case_id, key)
    return await reading_service.groups(session, case_id, criteria, question.population)


async def _why_empty(session, case_id: uuid.UUID, key: str, question) -> str:
    """Why a question produced no groups at all.

    Asked only when it produced none, and never guessed: a screen that drew an
    empty page would report a case with no bank statement and a case whose every
    credit was explained as the same thing.
    """
    if key == counterparty.COUNTERPARTY_QUESTION_KEY:
        found = await counterparty.view(session, case_id)
        return found.reason or found.population.reason
    if key == receipts.RECEIPT_QUESTION_KEY:
        return "No bank statement is attached to this case, so there are no credits to group."
    if question.population is None:
        return ""
    return await populations.why_empty(session, case_id, question.population)


def _approvable(key: str) -> bool:
    """Whether this question's groups can be approved rather than decided about.

    One function, read by every route that describes a group, because four routes
    return the same group and a flag derived in one of them is a flag the other
    three get wrong. A group that lost its button after an auditor took one row
    out of it would look settled by something they did.
    """
    return key == classification.ACCOUNT_ROLE_QUESTION_KEY


async def _roles_of(session, case_id: uuid.UUID, key: str):
    """How each account under the chart's groups is classified, or None.

    Only the chart of accounts has roles. On every other question a row is a
    transaction, and a role beside it would be a field with nothing to say.
    """
    if key != classification.ACCOUNT_ROLE_QUESTION_KEY:
        return None
    return await classification_service.role_reader(session, case_id)


def _role_choices(key: str) -> list[S.RoleChoiceOut]:
    """Every role an account can be given, with the group each files it under.

    In the order of the groups, so a picker reads as the screen above it does.
    Not UNCLASSIFIED: it is what an account nobody could place is, not a role
    anybody gives one - an auditor who cannot place an account takes it out of
    the decision and says why.
    """
    if key != classification.ACCOUNT_ROLE_QUESTION_KEY:
        return []
    order = {grouping.key: index for index, grouping in enumerate(classification.GROUPINGS)}
    choices = []
    for option in account_roles.options():
        role = parse_role(option.value)
        if role is None or role is AccountRole.UNCLASSIFIED:
            continue
        group = classification.grouping_of(role)
        choices.append(
            S.RoleChoiceOut(
                value=option.value,
                label=option.label,
                describes=option.describes,
                group=group,
                group_label=classification.LABELS.get(group, group),
            )
        )
    return sorted(choices, key=lambda choice: order.get(choice.group, len(order)))


def _group_out(group, state: dict, *, approvable: bool = False, roles=None) -> S.ReadingGroupOut:
    """One group and whatever has been decided about it, in one shape.

    ``approvable`` is the question's, narrowed here by the group's own kind: only
    the classification offers approval at all, and a group of accounts nobody
    could place has no role to confirm even there. ``roles`` reads each account's
    role on that question, from :func:`_roles_of`.
    """

    def placed(member) -> tuple[str, bool]:
        if roles is None:
            return "", False
        role, confirmed = roles(member.reference or "", member.wording_key or "")
        return ("" if role is AccountRole.UNCLASSIFIED else role.value), confirmed

    held = state.get(group.key, {})
    members = [str(row_id) for row_id in (held.get("members") or [])]
    now = {str(m.row_id) for m in group.members if m.row_id is not None}
    decided = set(members)
    return S.ReadingGroupOut(
        key=group.key,
        label=group.label,
        kind=group.kind.value,
        decidable=reading_groups.decidable(group.kind),
        approvable=approvable and group.kind is not reading_groups.Kind.UNSETTLED,
        exception=group.exception,
        citation=group.citation,
        parent=group.parent,
        total=group.total,
        selected=len(group.selected),
        excluded=len(group.excluded),
        wordings=group.wordings,
        tally=group.tally,
        answered=group.answered,
        settled=group.settled,
        amount=group.amount,
        tax=group.tax,
        members=[
            S.GroupMemberOut(
                row_id=m.row_id,
                source_kind=m.source_kind,
                reference=m.reference,
                occurred_on=m.occurred_on,
                counterparty=m.counterparty,
                verdict=m.verdict,
                description=m.description,
                amount=m.amount,
                tax=m.tax,
                wording_key=m.wording_key,
                reason=m.reason,
                excluded_by_auditor=m.excluded_by_auditor,
                exclusion_reason=m.exclusion_reason,
                moved_from=m.moved_from,
                role=placed(m)[0],
                role_confirmed=placed(m)[1],
                label=m.label,
                settled=m.settled,
            )
            for m in group.members
        ],
        proposed=reading_groups.proposed(group),
        decision=held.get("decision", ""),
        decision_note=held.get("note", ""),
        decided_by=held.get("actor", ""),
        decided_at=held.get("decided_at", ""),
        recommendation_id=held.get("recommendation_id", ""),
        request_status=held.get("request_status", ""),
        request_withdrawn=bool(held.get("request_withdrawn")),
        # What has moved since the decision was taken. Shown rather than
        # absorbed: a finding confirmed over seventeen is not a finding over
        # nineteen, and neither is it quietly still a finding over seventeen
        # when two of them have gone.
        arrived_since=len(now - decided) if held else 0,
        gone_since=len(decided - now) if held else 0,
    )


@router.post(
    "/readings/{number}/{key}/groups/{group_key}/answer",
    response_model=S.GroupAnsweredOut,
)
async def answer_reading_group(
    case_id: uuid.UUID,
    number: str,
    key: str,
    group_key: str,
    payload: S.GroupAnswerBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """One answer for every description under a group, which is how an auditor works.

    The reading is settled per description and has to stay so - two identical
    descriptions must not get two answers. But nobody reads sixty-one lines of
    raw material and power one description at a time to agree that they are
    ordinary inputs; they look at the group the reading made of them and say so
    once. This is that, and it writes exactly what answering each description
    would have written: the same store, the same two acts.

    AGREE agrees each reading as it stands. Any other answer is the auditor's
    own: a reading that already says it is agreed, and one that says something
    else is answered differently - recorded as theirs, as the per-description
    answer records it. Only the rows still selected: a row taken out of the
    group's decision is not part of what the auditor is answering about.
    """
    case = await _require_case(session, case_id)
    question, _ = await _asking(session, case_id, number, key)
    if key == classification.ACCOUNT_ROLE_QUESTION_KEY:
        # The other way round from approving: an account's reading and its role
        # are confirmed together there, and answering the reading alone here
        # would agree a role nobody confirmed.
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            "A group of accounts is settled by approving it, which confirms each account's role.",
        )
    said = payload.answer.strip().upper()
    agree = said == "AGREE"
    label: Label | None = None
    if not agree:
        try:
            label = Label(said)
        except ValueError:
            label = None
        if label is None or label is Label.EXCLUDED:
            # EXCLUDED is a reading's answer, never an auditor's: an exception
            # applying is something the reading identifies and the auditor
            # agrees with, and there is no exception to name from here.
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                "The answer is AGREE, or one of ENGAGES, NOT_ENGAGED or UNCLEAR.",
            )

    try:
        groups = await _groups_of(session, case_id, key, question)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    group = next((g for g in groups if g.key == group_key), None)
    if group is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"No group {group_key!r} under rule {number}'s {key!r} question.",
        )
    keys = list(dict.fromkeys(m.wording_key for m in group.selected if m.wording_key))
    if not keys:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Nothing under {group.label!r} carries a description to answer.",
        )

    held = await receipts.held_for(session, case.taxpayer_id, key)
    to_agree: list[str] = []
    to_answer: list[str] = []
    unread = 0
    for wording_key in keys:
        read = held.readings.get(wording_key)
        if agree:
            if read is None:
                unread += 1
            elif not read.confirmed:
                to_agree.append(wording_key)
        elif read is not None and read.label is label:
            if not read.confirmed:
                to_agree.append(wording_key)
        else:
            to_answer.append(wording_key)

    agreed = await receipts.confirm(session, case.taxpayer_id, key, to_agree, by=actor)
    reason = payload.reason.strip()
    wordings = None
    answered = 0
    for wording_key in to_answer if label is not None else ():
        row = await receipts.relabel(
            session, case.taxpayer_id, key, wording_key, label, by=actor, reason=reason
        )
        if row is None:
            # Nothing read it, so there was nothing to relabel: the answer is
            # recorded as a reading of the auditor's own, as the route that
            # answers one description records it.
            if wordings is None:
                wordings = await reading_service.wordings(session, case_id, question.population)
            wording = receipts.find(wordings, wording_key)
            if wording is None:
                continue
            await receipts.answer(session, case.taxpayer_id, key, wording, label, by=actor, reason=reason)
        answered += 1
    await session.commit()
    return S.GroupAnsweredOut(group=group_key, agreed=agreed, answered=answered, unread=unread)


@router.get("/readings/{number}/{key}/groups", response_model=S.ReadingGroupsOut)
async def read_reading_groups(
    case_id: uuid.UUID, number: str, key: str, session: AsyncSession = Depends(get_session)
):
    """This question's rows, divided into the populations an auditor argues about.

    Derived on every read and never stored. A group is what the readings say it
    is; storing membership would create a second answer that drifts from the
    first, and the first is the one in the letter.
    """
    await _require_case(session, case_id)
    rule, question = _question_of(number, key)
    try:
        groups = await _groups_of(session, case_id, key, question)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    state = await group_decisions.state_of(session, case_id, key)
    roles = await _roles_of(session, case_id, key)
    return S.ReadingGroupsOut(
        rule=rule.number,
        question=key,
        asking=question.asking,
        # What this rule permits, from the rule. A screen that drew three
        # buttons where the provision raises an observation would be a rule
        # enforced by a button.
        decisions=[item.value for item in question.decisions],
        groups=[_group_out(group, state, approvable=_approvable(key), roles=roles) for group in groups],
        available=bool(groups),
        reason="" if groups else await _why_empty(session, case_id, key, question),
        roles=_role_choices(key),
    )


@router.post(
    "/readings/{number}/{key}/groups/{group_key}/approve",
    response_model=S.GroupApprovedOut,
)
async def approve_reading_group(
    case_id: uuid.UUID,
    number: str,
    key: str,
    group_key: str,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Confirms every account under one group, at the role its own reading names.

    The classification's only question, and it is not a decision in the sense the
    route below means: nothing is found and nothing is disallowed. What happens is
    that twenty accounts are settled in one action instead of twenty, which is the
    reason they are grouped at all.

    The role is each account's own, never the group's. A group is several roles -
    the VAT control accounts are six - and taking the heading as the answer would
    confirm an input tax account as an output one because they were settled
    together.
    """
    await _require_case(session, case_id)
    _, question = _question_of(number, key)
    if question.key != classification.ACCOUNT_ROLE_QUESTION_KEY:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"{key!r} is settled one reading at a time and one decision at a time, not by approving a group.",
        )
    try:
        approved = await classification_service.approve(session, case_id, group_key, by=actor)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    except ValueError as error:
        # A group with no role to confirm. Refused with the reason rather than
        # approved as nothing, because a button that silently does nothing reads
        # as work done.
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    await session.commit()
    return S.GroupApprovedOut(
        group=group_key,
        confirmed=approved.confirmed,
        agreed=approved.agreed,
        unplaced=approved.unplaced,
        withheld=approved.withheld,
    )


@router.post("/readings/{number}/{key}/groups/{group_key}/decision")
async def decide_reading_group(
    case_id: uuid.UUID,
    number: str,
    key: str,
    group_key: str,
    payload: S.GroupDecisionBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """What the auditor decided about one population, over the rows still in it.

    Three things are checked before anything is written, and each is a claim the
    record would otherwise carry without support: that the rule offers this
    decision at all, that the group is one a decision can be taken about, and
    that the group still exists. None of them is a matter for the screen.
    """
    await _require_case(session, case_id)
    rule, question = _question_of(number, key)
    try:
        decision = GroupDecision(payload.decision.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{payload.decision!r} is not one of {', '.join(item.value for item in GroupDecision)}.",
        ) from error
    if decision not in question.decisions:
        # The rule's own limit, enforced where the decision is written. Article
        # 49 raises an observation and never disallows, and a request that
        # arrived by any other route would record a finding the provision does
        # not support.
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Rule {rule.number} does not offer {decision.value} on this question. It offers "
            f"{', '.join(item.value for item in question.decisions)}.",
        )

    try:
        groups = await _groups_of(session, case_id, key, question)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    group = next((g for g in groups if g.key == group_key), None)
    if group is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"No group {group_key!r} under rule {rule.number}'s {key!r} question.",
        )
    if not reading_groups.decidable(group.kind):
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{group.label!r} is not a population a decision can be taken about: "
            "there is nothing to confirm about rows the criteria never reached, and nothing "
            "to do about rows nobody has read except read them.",
        )

    try:
        held, recommendation = await group_decisions.decide(
            session,
            case_id,
            key,
            group,
            decision=decision,
            note=payload.note.strip(),
            actor=actor,
            document_kind=payload.document_kind,
            rule_number=rule.number,
        )
    except group_decisions.NoRoundYet as error:
        # Not a fault, and not a five-hundred. The case has had no round, an
        # evidence request belongs to one, and the remedy is a button away.
        raise HTTPException(http_status.HTTP_409_CONFLICT, str(error)) from error
    await group_decisions.reflect_in_findings(
        session,
        case_id,
        key,
        group,
        decision=decision,
        rule_title=rule.title,
        note=payload.note.strip(),
        actor=actor,
    )
    await session.commit()
    state = await group_decisions.state_of(session, case_id, key)
    return {
        "group": _group_out(
            group, state, approvable=_approvable(key), roles=await _roles_of(session, case_id, key)
        ),
        "recommendation_id": str(recommendation.id) if recommendation is not None else "",
        "decided_at": held.decided_at.isoformat() if held.decided_at else "",
    }


@router.post("/readings/{number}/{key}/rows/{row_id}/override")
async def override_reading_row(
    case_id: uuid.UUID,
    number: str,
    key: str,
    row_id: uuid.UUID,
    payload: S.RowOverrideBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor's answer about one transaction: decided, taken out, or moved.

    The half a reading cannot carry. Eighteen catering lines may share a
    description word for word, and the seventeenth is the one with a contract
    behind it - so the reading stays the model's answer about the words and this
    is the auditor's answer about a row.

    Three acts, and they are not variants of each other. Excluding says this
    decision is not about that row. Moving says the reading filed it under the
    wrong heading. Deciding says what the row is, which is the one an auditor
    working a group row by row spends their day on.
    """
    await _require_case(session, case_id)
    rule, question = _question_of(number, key)
    try:
        action = OverrideAction(payload.action.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{payload.action!r} is not one of {', '.join(item.value for item in OverrideAction)}.",
        ) from error

    verdict: RowVerdict | None = None
    if action is OverrideAction.DECIDE:
        if payload.verdict is None:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A decision about a row has to say what was decided: "
                f"{', '.join(item.value for item in RowVerdict)}.",
            )
        verdict = RowVerdict(payload.verdict)
    elif payload.verdict is not None:
        # An exclusion carrying a verdict would be two answers to one row, and
        # the store would keep only the one the action implies.
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A verdict belongs to a decision. Taking a row out of this decision or moving it to "
            "another group says nothing about what the transaction is.",
        )

    reason = payload.reason.strip()
    if not reason:
        if verdict is None:
            # Required on an exclusion and a move, as it is in the database.
            # "Excluded" with no account of it is not an audit trail, and the
            # row comes back in a report with nothing to say for itself.
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A row taken out of a decision needs a reason. It goes on the record beside the row.",
            )
        # A decision is its own account. Demanding a sentence for each of
        # twelve rows would buy nothing the verdict does not already say, and
        # would cost the review it exists to make possible.
        reason = ROW_VERDICT_LABELS[verdict]

    try:
        groups = await _groups_of(session, case_id, key, question)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    found = next(
        (m for group in groups for m in group.members if m.row_id == row_id),
        None,
    )
    if found is None:
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND,
            f"Rule {rule.number}'s {key!r} question is not put to that row.",
        )

    to_group = payload.to_group.strip()
    if action is OverrideAction.MOVE:
        if key == counterparty.COUNTERPARTY_QUESTION_KEY:
            # The group here is a party the file named, not a classification
            # somebody chose. Moving a receipt to another payer's group would
            # be asserting it came from them, which nothing in the file says.
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A receipt is grouped by the counterparty the statement names, so there is no "
                "group to move it to. Take it out of the decision instead, with the reason.",
            )
        if to_group not in {group.key for group in groups}:
            raise HTTPException(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"{to_group!r} is not a group this question produces.",
            )

    try:
        source = ReadingSource(found.source_kind)
    except ValueError as error:  # pragma: no cover - the member carries the enum's own value
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    await group_store.override(
        session,
        case_id,
        key,
        source_kind=source,
        row_id=row_id,
        action=action,
        reason=reason,
        to_group=to_group,
        verdict=verdict,
        actor=actor,
    )
    where = found.reference or "unreferenced row"
    if verdict is not None:
        title = f"{ROW_VERDICT_LABELS[verdict]}: {where}"
    elif action is OverrideAction.EXCLUDE:
        title = f"Row taken out of a decision: {where}"
    else:
        title = f"Row moved to {to_group}: {where}"
    await service.record_event(
        session,
        case_id=case_id,
        event_type=EventType.EXCEPTION_DECIDED,
        title=title,
        detail={
            "question": key,
            "rule": rule.number,
            "reason": reason,
            "to_group": to_group,
            "verdict": verdict.value if verdict is not None else "",
        },
        actor=actor or "Auditor",
    )
    await session.commit()
    groups = await _groups_of(session, case_id, key, question)
    state = await group_decisions.state_of(session, case_id, key)
    roles = await _roles_of(session, case_id, key)
    return {
        "groups": [_group_out(group, state, approvable=_approvable(key), roles=roles) for group in groups]
    }


@router.delete("/readings/{number}/{key}/rows/{row_id}/override")
async def clear_reading_row_override(
    case_id: uuid.UUID,
    number: str,
    key: str,
    row_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
):
    """Puts a row back where the reading placed it."""
    await _require_case(session, case_id)
    rule, question = _question_of(number, key)
    changed = await group_store.clear_override(session, case_id, key, row_id)
    if changed:
        # Recorded, because putting a row back into a decision is as much a
        # judgement as taking it out - and a trail that holds only the first
        # half reads as a row still excluded.
        await service.record_event(
            session,
            case_id=case_id,
            event_type=EventType.EXCEPTION_DECIDED,
            title="Row put back into a decision",
            detail={"question": key, "rule": rule.number, "row": str(row_id)},
            actor="Auditor",
        )
    await session.commit()
    try:
        groups = await _groups_of(session, case_id, key, question)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    state = await group_decisions.state_of(session, case_id, key)
    roles = await _roles_of(session, case_id, key)
    return {
        "cleared": changed,
        "groups": [_group_out(group, state, approvable=_approvable(key), roles=roles) for group in groups],
    }


# ----------------------------------------------- what a taxpayer buys and sells
@router.get("/activity-profile", response_model=S.ActivityProfilesOut)
async def read_activity_profile(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Both registers grouped by what their descriptions say, side by side.

    Rule 16's other half. The reading beside it says which individual lines an
    auditor would have to ask about; this says what the register looks like,
    which is what they want first - twelve lines flagged out of four hundred
    tells nobody whether the four hundred look like a retailer or a contractor.

    Answers from what is stored and calls no model, for the reason every other
    reading screen does.
    """
    await _require_case(session, case_id)
    found = await activity_profile.both(session, case_id)
    return S.ActivityProfilesOut(
        sales=_profile_out(found["sales"]),
        purchases=_profile_out(found["purchases"]),
        note=found["note"],
    )


def _profile_out(profile) -> S.ActivityProfileOut:
    return S.ActivityProfileOut(
        side=profile.side.value,
        slices=[
            S.ActivitySliceOut(
                label=item.label,
                wordings=item.wordings,
                lines=item.lines,
                amount=item.amount,
                tax=item.tax,
                share=item.share,
                placed=item.placed,
            )
            for item in profile.slices
        ],
        lines=profile.lines,
        wordings=profile.wordings,
        amount=profile.amount,
        available=profile.available,
        reason=profile.reason,
    )


@router.post("/activity-profile/{side}/read")
async def read_activity_profile_side(
    case_id: uuid.UUID, side: str, session: AsyncSession = Depends(get_session)
):
    """Groups whatever descriptions this register carries and nobody has grouped.

    Cheap to call twice: a description that already sits in a group is not
    re-grouped, so a second open groups nothing.
    """
    await _require_case(session, case_id)
    try:
        which = activity_profile.Side(side.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{side!r} is not one of {', '.join(item.value for item in activity_profile.Side)}.",
        ) from error
    llm, _ = build_traced_llm_service()
    try:
        outcome = await activity_profile.read(session, llm, case_id, which)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    await session.commit()
    found = await activity_profile.both(session, case_id)
    return {
        "outcome": outcome,
        "sales": _profile_out(found["sales"]),
        "purchases": _profile_out(found["purchases"]),
        "note": found["note"],
    }


# ------------------------------------- receipts the sales register cannot place
@router.get("/counterparties")
async def read_counterparties(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Rule 22's second question: who paid, and whether the register knows them.

    Calls no model - the counterparty was read when the deposit was read, and
    this is set membership over what the reading already produced and what the
    register already holds. Which is also why it costs nothing to re-run.
    """
    await _require_case(session, case_id)
    try:
        found = await counterparty.view(session, case_id)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    return {
        "ran": found.ran,
        "reason": found.reason,
        "customers": found.customers,
        "population": {
            "credits": found.population.credits,
            "considered": found.population.considered,
            "excluded": found.population.excluded,
            "excluded_under": found.population.excluded_under,
            "reason": found.population.reason,
        },
        "traced": [
            {
                "name": item.name,
                "key": item.key,
                "group_key": counterparty.group_key(item.key),
                "state": item.state.value,
                "customer": item.customer,
                "basis": item.basis,
                "received": str(item.received),
                "count": item.count,
                # Carried beside the receipts and never subtracted from them:
                # one receipt settles several invoices and one invoice is paid
                # in instalments, so a "difference" would be a number inviting
                # the conclusion this check refuses to draw.
                "invoiced": str(item.invoiced),
                "invoices": item.invoices,
                "receipts": [
                    {
                        "row_id": str(receipt.row_id) if receipt.row_id else "",
                        "row_number": receipt.row_number,
                        "described": receipt.described,
                        "named": receipt.named,
                        "amount": str(receipt.amount),
                        "occurred_on": receipt.occurred_on.isoformat() if receipt.occurred_on else "",
                    }
                    for receipt in item.receipts
                ],
            }
            for item in found.traced
        ],
    }


@router.post("/taxpayer-names")
async def add_taxpayer_name(
    case_id: uuid.UUID,
    payload: S.TaxpayerAliasBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor establishing a trading name as the taxpayer's own.

    The same shape as establishing an account, and for the same reason: an
    exclusion resting on a name is only as good as the evidence for the name,
    and this records that the evidence is their judgement rather than a document
    the case holds.
    """
    case = await _require_case(session, case_id)
    record = await taxpayer_names.remember(
        session,
        case.taxpayer_id,
        payload.name,
        source=AliasSource.AUDITOR,
        by=actor,
    )
    await session.commit()
    named = payload.name.strip()
    return {
        "name": named,
        "added": record is not None,
        # Two ways to add nothing, and they are not the same thing. A name
        # already held is a no-op; a name with nothing identifying left after
        # normalisation - "شركة", "LLC" - was refused, because a row for one
        # would match every company at once.
        "already_held": record is None and bool(identity.normalise(named)),
        "not_a_name": bool(named) and not identity.normalise(named),
    }


@router.get("/purchases")
async def read_purchases(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """What each distinct purchase description was read as, for the auditor to settle.

    The screen behind the check that looks for expenditure whose deductibility
    has to be established. Until these are settled that check reports how much
    of the register nothing could classify, which is the honest answer and not
    a useful one - this is where it stops being the answer.

    **Answers from what is stored and calls no model.** It used to read the
    register here, before returning anything, so the first open of the screen
    waited on a model call over every unanswered description - and the panel
    renders nothing at all until this resolves, which made a slow reading and
    an empty queue look identical. On a register of sixty-seven Arabic
    descriptions that was the difference between "there is nothing for you to
    do" and "there are sixty-seven things for you to do". The reading is a
    separate call the screen makes for itself, with somewhere to say so.
    """
    await _require_case(session, case_id)
    try:
        return await deductibility_service.view(session, case_id)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error


@router.post("/purchases/read")
async def read_purchase_descriptions(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Reads whatever descriptions nobody has answered, and returns the view.

    Separate from the GET so the screen can draw before this finishes. Cheap to
    call twice: the service refuses to re-read a wording that already has an
    answer, so the second open reads nothing.
    """
    await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    try:
        await deductibility_service.run(session, llm, case_id)
        view = await deductibility_service.view(session, case_id)
    except LookupError as error:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, str(error)) from error
    await session.commit()
    return view


@router.post("/purchases/confirm")
async def confirm_purchases(
    case_id: uuid.UUID,
    payload: ReceiptConfirmBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Agrees a set of readings. Nothing counts in the check until this."""
    case = await _require_case(session, case_id)
    changed = await receipts.confirm(
        session,
        case.taxpayer_id,
        DEDUCTIBILITY_QUESTION_KEY,
        payload.keys,
        by=actor,
    )
    await session.commit()
    return {"confirmed": changed}


@router.post("/purchases/{key}/label")
async def relabel_purchase(
    case_id: uuid.UUID,
    key: str,
    payload: ReceiptLabelBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor disagreeing with a reading, which is why it is shown."""
    case = await _require_case(session, case_id)
    try:
        label = Label(payload.label.strip().upper())
    except ValueError as error:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{payload.label!r} is not one of {', '.join(item.value for item in Label)}.",
        ) from error
    row = await receipts.relabel(
        session,
        case.taxpayer_id,
        DEDUCTIBILITY_QUESTION_KEY,
        key,
        label,
        by=actor,
        reason=payload.reason.strip(),
    )
    if row is None:
        wording = receipts.find(await deductibility_service.wordings(session, case_id), key)
        if wording is None:
            raise HTTPException(http_status.HTTP_404_NOT_FOUND, _NOT_ON_THIS_CASE)
        row = await receipts.answer(
            session,
            case.taxpayer_id,
            DEDUCTIBILITY_QUESTION_KEY,
            wording,
            label,
            by=actor,
            reason=payload.reason.strip(),
        )
    await session.commit()
    return {"key": key, "label": row.label, "confirmed": row.confirmed}


@router.post("/bank-accounts")
async def add_bank_account(
    case_id: uuid.UUID,
    payload: BankAccountBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor establishing an account as the taxpayer's.

    Recorded as their word rather than as the file's, because it is: the
    screen has to be able to say that an exclusion rests on their judgement
    rather than on a statement the case holds.
    """
    case = await _require_case(session, case_id)
    record = await bank_accounts.remember(
        session,
        case.taxpayer_id,
        payload.reference,
        source=AccountSource.AUDITOR,
        by=actor,
        label=payload.label.strip(),
    )
    await session.commit()
    return {
        "reference": payload.reference.strip(),
        "added": record is not None,
        "already_held": record is None and bool(payload.reference.strip()),
    }


@router.get("/regulatory/sweep")
async def read_regulatory_sweep(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The latest sweep: what it found, and how much of the corpus it covered."""
    await _require_case(session, case_id)
    return await sweep_service.view(session, case_id)


@router.get("/regulatory/sweep/articles/{number}")
async def read_article_coverage(
    case_id: uuid.UUID,
    number: int,
    document: str = Query("", description="Narrows to one instrument where the number is ambiguous."),
    session: AsyncSession = Depends(get_session),
):
    """What became of one article on this case.

    The answer to "did you go through Article 50?", served from the stored
    coverage record rather than from a model - so it can be wrong in a way an
    auditor can point at, rather than fluent in a way they cannot check.
    """
    await _require_case(session, case_id)
    return await sweep_service.article(session, case_id, number, document_code=document)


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
    created = next((r for r in view.requests if r.id == request.id), None)
    if created is None:
        # It was written a line ago, so its absence means the view is not
        # showing something that exists rather than that the request failed.
        # Said plainly: a bare next() raised StopIteration here, which FastAPI
        # turns into an unexplained 500 with nothing in it to debug from.
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                f"Request {request.request_number} was created but could not be read back. "
                "The request exists; the evidence view is not returning it."
            ),
        )
    return created


@router.patch("/requests/{request_id}", response_model=S.TaxpayerRequestOut)
async def update_taxpayer_request(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.RequestStatusUpdate,
    session: AsyncSession = Depends(get_session),
):
    case = await _require_case(session, case_id)
    request = await service.update_request_status(session, request_id, RequestStatus(payload.status))
    if request is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Request not found.")
    if request.status is RequestStatus.SENT:
        await services.advance_status(session, case, "REQUEST_SENT")
    elif request.status in (RequestStatus.RECEIVED, RequestStatus.PARTIALLY_RECEIVED):
        await services.advance_status(session, case, "EVIDENCE_RECEIVED")
    view = await service.evidence_view(session, case_id, None)
    return next(r for r in view.requests if r.id == request_id)


@router.patch("/requests/items/{item_id}", response_model=S.RequestItemOut)
async def update_request_item(
    case_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: S.RequestItemUpdate,
    session: AsyncSession = Depends(get_session),
):
    """Withdraws a request item, or puts a withdrawn one back in play."""
    await _require_case(session, case_id)
    item = await service.update_request_item(session, case_id, item_id, payload)
    if item is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Request item not found.")
    await session.commit()
    return item


@router.patch("/submissions/{submission_id}", response_model=S.SubmissionOut)
async def review_submission(
    case_id: uuid.UUID,
    submission_id: uuid.UUID,
    payload: S.SufficiencyReview,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records whether a received document actually answers what was asked.

    Receiving a document has never made the evidence sufficient. This is where
    that judgement is made, by a named person, and it is what moves the item
    from received to answered - or leaves it outstanding.
    """
    payload.reviewed_by = actor  # the caller's claim is not evidence
    case = await _require_case(session, case_id)
    result = await service.review_submission(session, case_id, submission_id, payload)
    if result is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if payload.sufficiency is EvidenceSufficiency.SUFFICIENT:
        await services.advance_status(session, case, "EVIDENCE_RECEIVED")
    await session.commit()
    return result


class RelationshipBody(S.Model):
    """A relationship the auditor writes: two populations, put against each other."""

    title: str
    question: str = ""
    #: A comparison probe: this side's document, measure and filter, and
    #: 'against' with the other's. Either side may add populations ('plus').
    spec: dict


@router.get("/relationships")
async def read_relationships(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The relationships between this case's documents, proposed or confirmed, measured."""
    await _require_case(session, case_id)
    return await relationships.listed(session, case_id)


@router.post("/relationships", status_code=http_status.HTTP_201_CREATED)
async def write_relationship(
    case_id: uuid.UUID,
    payload: RelationshipBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor's own relationship, confirmed as it is written.

    Refused, in words, where it is not a comparison, where the probe parser
    will not read it, and where the case already measures the same two sides.
    """
    await _require_case(session, case_id)
    try:
        record = await relationships.write(
            session, case_id, title=payload.title, question=payload.question, spec=payload.spec, actor=actor
        )
    except relationships.Refused as error:
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    await session.commit()
    return {"id": str(record.id), "key": record.key, "status": record.status.value}


@router.post("/relationships/{probe_id}/question", status_code=http_status.HTTP_201_CREATED)
async def raise_from_relationship(
    case_id: uuid.UUID,
    probe_id: uuid.UUID,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """A confirmed relationship's gap, opened as a question in Investigation.

    The route a relationship takes towards a finding: a question first, worked
    and settled there like any other. Refused, in words, where there is nothing
    to raise or where Investigation already asks it.
    """
    await _require_case(session, case_id)
    try:
        record = await relationships.raise_question(session, case_id, probe_id, actor=actor)
    except relationships.Refused as error:
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Relationship not found.")
    await service.record_event(
        session,
        case_id=case_id,
        round_number=record.opened_round if record.round_id is not None else None,
        event_type=EventType.INVESTIGATION_RUN,
        title=f"Question raised from a relationship: {record.signal_statement[:120]}",
        detail={"hypothesis_id": str(record.id), "origin": record.origin.value, "probe_id": str(probe_id)},
        actor=actor,
    )
    await session.commit()
    return {"id": str(record.id), "state": record.state.value}


@router.patch("/probes/{probe_id}", status_code=http_status.HTTP_200_OK)
async def update_probe(
    case_id: uuid.UUID,
    probe_id: uuid.UUID,
    payload: S.ProbeUpdate,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Accepts a question asked of this case, or sets one aside.

    Nothing here touches the rule catalogue: a probe stays a question about one
    case until a human promotes it in code, with a test.
    """
    await _require_case(session, case_id)
    if not await service.update_probe(session, case_id, probe_id, payload):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Probe not found.")
    await session.commit()
    return {"probe_id": str(probe_id), "status": payload.status.value}


@router.post("/flags/{flag_id}/decision", status_code=http_status.HTTP_201_CREATED)
async def record_flag_decision(
    case_id: uuid.UUID,
    flag_id: uuid.UUID,
    payload: S.DecisionBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> dict:
    payload.decided_by = actor  # the caller's claim is not evidence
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


def _check_ask(payload: S.IssueAskBody) -> None:
    """What an ask has to say before it can join a letter to a taxpayer."""
    if not payload.question.strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Say what is being asked for. An empty item reaches the taxpayer as a blank line.",
        )
    # The two shapes are refused rather than reconciled. A document kind on a
    # question would put a file into the matching pass nobody asked for, and a
    # document ask with no kind cannot be matched against anything that arrives.
    if payload.ask_kind is S.AskKind.DOCUMENT and payload.document_kind is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A request for a document has to name which document.",
        )
    if payload.ask_kind is S.AskKind.INFORMATION and payload.document_kind is not None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A question names no document. Ask for the document separately if one is needed.",
        )


@router.post(
    "/flags/{flag_id}/ask",
    response_model=S.IssueAskOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def ask_the_taxpayer_about_a_flag(
    case_id: uuid.UUID,
    flag_id: uuid.UUID,
    payload: S.IssueAskBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> S.IssueAskOut:
    """Records an ask about one issue and holds it with the others.

    Nothing goes out here. The ask joins the case's pending request and waits
    there until the auditor says the review is finished, which is what turns a
    screen's worth of individual asks into one letter the taxpayer can answer.
    """
    payload.decided_by = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    _check_ask(payload)

    latest = await service.resolve_round(session, case_id, None)
    result = await service.ask_about_flag(
        session, case_id, flag_id, payload, latest.round_number if latest else 1
    )
    if result is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Flag not found.")
    return result


@router.post("/ask/draft", response_model=S.AskDraftOut)
async def draft_the_ask(
    case_id: uuid.UUID,
    payload: S.AskDraftBody,
    session: AsyncSession = Depends(get_session),
) -> S.AskDraftOut:
    """The request line, written before the auditor opens the box.

    Pressing "Ask the taxpayer" used to give an empty textarea, on every surface,
    while the panel above it already showed the headline, a worked example, what
    would resolve the matter and which document would answer it. On a case with
    forty issues that is forty requests composed from nothing.

    Composed in Python and rewritten by a model where one is reachable. The
    rewrite may not add a figure the draft did not carry and may not leak the
    platform's own vocabulary, so a model can improve the English of a request
    and cannot change what is being asked for - which matters more here than
    almost anywhere, because this text goes to a taxpayer under a statutory
    process. With no model, the deterministic draft is what the auditor gets,
    and the response says so rather than letting a thinner sentence read as a
    failure.

    Nothing is stored. The auditor edits what comes back and presses Add, which
    is the call that records anything.
    """
    case = await _require_case(session, case_id)
    # The article, never the rule. What the screen holds for exactly this
    # population first; failing that, what is recorded for the check behind it;
    # failing both, nothing - a request may cite no article, and may not cite
    # one nobody recorded.
    article = payload.article.strip() or await citing.article_for(session, case_id, payload.check_code)
    drafted = ask_drafting.compose(
        ask_drafting.Material(
            subject=payload.subject,
            ask_kind=payload.ask_kind,
            remediation=payload.remediation,
            count=payload.count,
            references=tuple(payload.references),
            document_kind=payload.document_kind,
            settled_by=tuple(payload.settled_by),
            unsettled=payload.unsettled,
            article=article,
        )
    )
    if not drafted.question:
        return S.AskDraftOut(question="", basis=drafted.basis, opener_only=True)

    llm, _ = build_traced_llm_service()
    polished = await drafting.polish_ask(
        llm,
        case_number=case.case_number,
        ask_kind="a document" if payload.ask_kind is S.AskKind.DOCUMENT else "an explanation",
        # What the request is about, without the rule the screen headed it with:
        # a model shown "Rule 15" is a model that may write it back.
        subject=corr_without_rules(payload.subject),
        draft=drafted.question,
        # So a rewrite cannot tidy away the records the request is about, nor
        # the documents it asks for. A polished sentence that lost "General
        # ledger" would be the vague request this exists to replace, arriving
        # back by a different door.
        names=[
            *payload.references,
            *(DOCUMENT_KIND_LABELS[kind] for kind in payload.settled_by),
            # Nor the article it cites: a request that lost it would be asking
            # under nothing, and one that reworded it would be citing something
            # nobody recorded.
            *([article] if article else []),
        ],
    )
    return S.AskDraftOut(
        question=polished,
        basis=drafted.basis,
        opener_only=drafted.opener_only,
        polished=polished != drafted.question,
    )


@router.post("/ask", response_model=S.IssueAskOut, status_code=http_status.HTTP_201_CREATED)
async def ask_the_taxpayer(
    case_id: uuid.UUID,
    payload: S.IssueAskBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> S.IssueAskOut:
    """An ask that belongs to no issue, because nothing raised it but the auditor.

    The checks and the reading between them do not cover everything, and an
    auditor who has to attach what they noticed to the nearest issue that half
    fits leaves an evidence request filed against a rule that was never the
    point. It joins the same pending request and leaves in the same letter.
    """
    payload.decided_by = actor
    await _require_case(session, case_id)
    _check_ask(payload)

    latest = await service.resolve_round(session, case_id, None)
    result = await service.ask_about_flag(
        session, case_id, None, payload, latest.round_number if latest else 1
    )
    if result is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return result


@router.get("/review-status", response_model=S.ReviewStatusOut)
async def read_review_status(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> S.ReviewStatusOut:
    """How far the auditor has got through the issues, and what is waiting to go out."""
    await _require_case(session, case_id)
    return await service.review_status(session, case_id)


@router.post("/review-complete", response_model=S.ReviewCompletedOut)
async def complete_issue_review(
    case_id: uuid.UUID,
    payload: S.CompleteReviewBody,
    session: AsyncSession = Depends(get_session),
) -> S.ReviewCompletedOut:
    """Finishes the review and drafts one letter from every ask accumulated.

    Refuses while any issue has no decision, and names what is left - unless
    the auditor says to go anyway. Drafting from a partial review produces a
    letter indistinguishable from one written after a full pass, carrying only
    the asks that happened to exist, and the auditor is the one who can tell
    whether that is what they meant.

    So the refusal is a first answer rather than the only one: the screen puts
    the names in front of them and asks, and `even_though_undecided` is what
    comes back when they have read the list. What it is not is a way to lose
    the fact - the count goes onto the event either way.
    """
    await _require_case(session, case_id)
    result = await service.complete_review(session, case_id, payload)
    if not result.status.can_complete and not payload.even_though_undecided:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=result.status.blocked_reason or "The review is not finished.",
        )
    return result


# ------------------------------------------- taxpayer correspondence (tab 5)
@router.get("/correspondence", response_model=S.CorrespondenceView)
async def read_correspondence(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The correspondence history: every draft and approved letter on the case."""
    await _require_case(session, case_id)
    return await service.correspondence_view(session, case_id)


@router.get("/completeness", response_model=S.CompletenessView)
async def read_completeness(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """What was asked of the taxpayer, against what they sent back.

    Reads confirmed readings only - see ``/completeness/asked-for``. An email
    recorded but not yet confirmed contributes nothing here and is counted as
    awaiting review, the same as a case with no model still gets the
    structured request and the workbooks compared and is told which half is
    missing, rather than shown a clean screen it has not earned.
    """
    await _require_case(session, case_id)
    result = await completeness.assess(session, case_id)
    return _completeness_out(result)


@router.get("/completeness/asked-for", response_model=list[S.AskReadingOut])
async def read_asked_for_review(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every request letter, with a model's reading of it proposed if it has none yet.

    This is the gate: nothing a model reads out of an email reaches the
    completeness comparison until an auditor has looked at this list and
    confirmed it. Opening this screen is what triggers the reading, not the
    completeness screen itself - GET is not normally expected to have a side
    effect, but the alternative is a review screen with nothing on it and a
    button to fill it, which is a worse version of the same trip.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    rows = await ask_review.pending(session, case_id, agent=AskedForAgent(llm), case_number=case.case_number)
    return [ask_review.reading_out(row["letter"], row["reading"]) for row in rows]


@router.post("/completeness/asked-for/{correspondence_id}/reread", response_model=S.AskReadingOut)
async def reread_asked_for(
    case_id: uuid.UUID, correspondence_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    """Asks the model again. A no-op once the letter is confirmed.

    For the case where the first attempt failed - no model was configured, or
    it could not be reached - and trying again is now worth doing, rather than
    the auditor being stuck typing the whole reading in by hand.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    try:
        reading = await ask_review.propose(
            session,
            case_id,
            correspondence_id,
            agent=AskedForAgent(llm),
            case_number=case.case_number,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    letter = await session.get(Correspondence, correspondence_id)
    return ask_review.reading_out(letter, reading)


@router.post("/completeness/asked-for/{correspondence_id}/confirm", response_model=S.AskReadingOut)
async def confirm_asked_for(
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    payload: S.ConfirmAskReadingBody,
    session: AsyncSession = Depends(get_session),
):
    """Records what the auditor kept, edited or added after reading the model's proposal.

    This is the act that lets an email's ask reach the completeness
    comparison at all. Nothing here re-verifies a quote against the email -
    that guard is for the model, not for the auditor confirming what they
    themselves read.
    """
    try:
        reading = await ask_review.confirm(
            session,
            case_id,
            correspondence_id,
            items=[item.model_dump() for item in payload.items],
            confirmed_by=payload.confirmed_by,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    letter = await session.get(Correspondence, correspondence_id)
    return ask_review.reading_out(letter, reading)


# ---------------------------------------------- the response standard
@router.get("/response", response_model=list[S.ResponseClockOut])
async def case_response_clocks(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Where the taxpayer stands on every request on this case, oldest first.

    Every request, not the worst one. The caseload row shows the worst because
    it has a single cell; the case has room to show that the opening ask is at
    day 63 and the additional one raised last month is at day 22, and an
    auditor looking at the case needs both.
    """
    await _require_case(session, case_id)
    standard = Ladder.configured()
    described = standard.describe()
    found = await clocks.for_case(session, case_id, ladder=standard)
    return [S.ResponseClockOut.of(clock, described) for clock in found]


@router.post(
    "/requests/{request_id}/reminder",
    response_model=S.CorrespondenceOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def draft_reminder(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.DraftReminderBody,
    session: AsyncSession = Depends(get_session),
):
    """Drafts the reminder next due on one request.

    A draft, like every letter this platform composes. Nothing is sent: the
    auditor edits it, approves it and sends it, and the rung is only satisfied
    once that has happened.

    The corpus is built here rather than inside the composer, because retrieval
    is configured at the edge - and because a second reminder on a deployment
    with no corpus is still a letter worth sending, simply without the
    paragraph quoting the obligation.
    """
    case = await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    regulation = await rag_source.build(
        session,
        llm,
        period_start=case.tax_period_from,
        period_end=case.tax_period_to,
        case_id=case.case_number,
    )
    record, reason = await service.draft_reminder(
        session,
        case_id,
        request_id,
        due_at=payload.due_at,
        auditor_note=payload.auditor_note,
        recipient=payload.recipient,
        regulation=regulation,
    )
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    await session.commit()
    return await service._correspondence_out(session, record)


@router.post("/requests/{request_id}/extension", response_model=list[S.ResponseClockOut])
async def grant_extension(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.GrantExtensionBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Agrees a later date, and moves every rung of the standard with it."""
    await _require_case(session, case_id)
    request, reason = await service.grant_extension(session, case_id, request_id, payload, actor)
    if request is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    await session.commit()
    return await case_response_clocks(case_id, session)


@router.post("/requests/{request_id}/defer", response_model=list[S.ResponseClockOut])
async def defer_response_flag(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.DeferFlagBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Stops the flag interrupting until a date. It resolves nothing."""
    await _require_case(session, case_id)
    request, reason = await service.defer_response_flag(session, case_id, request_id, payload, actor)
    if request is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    await session.commit()
    return await case_response_clocks(case_id, session)


@router.post("/requests/{request_id}/contact", response_model=list[S.ResponseClockOut])
async def record_contact(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.RecordContactBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records a call or a visit, and any date it settled."""
    await _require_case(session, case_id)
    request, reason = await service.record_contact(session, case_id, request_id, payload, actor)
    if request is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    await session.commit()
    return await case_response_clocks(case_id, session)


def _determination_out(row) -> S.DeterminationOut:
    return S.DeterminationOut(
        id=row.id,
        request_id=row.request_id,
        days_elapsed=row.days_elapsed,
        outstanding=row.outstanding or [],
        reminders=row.reminders or [],
        coverage=row.coverage or {},
        effect=row.effect,
        basis=row.basis,
        treatment=row.treatment,
        treatment_label=NON_RESPONSE_TREATMENT_LABELS[row.treatment],
        treatment_note=row.treatment_note,
        penalty_position=row.penalty_position,
        penalty_position_label=PENALTY_POSITION_LABELS[row.penalty_position],
        penalty_limb=row.penalty_limb,
        penalty_limb_label=PENALTY_LIMB_LABELS.get(row.penalty_limb, "") if row.penalty_limb else "",
        penalty_note=row.penalty_note,
        citations=row.citations or [],
        decided_by=row.decided_by,
        decided_at=row.decided_at,
    )


async def _corpus_for(session: AsyncSession, case):
    """The regulatory corpus, resolved for this case's period.

    Built at the edge, like every other retrieval on this platform. A screen
    that cannot reach a corpus still opens; it shows no provisions and says
    which source answered nothing, rather than composing one.
    """
    llm, _ = build_traced_llm_service()
    return await rag_source.build(
        session,
        llm,
        period_start=case.tax_period_from,
        period_end=case.tax_period_to,
        case_id=case.case_number,
    )


@router.get("/requests/{request_id}/decision", response_model=S.DecisionProspectOut)
async def decision_prospect(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
):
    """Everything the auditor needs to decide, and nothing decided for them.

    The record, what is still outstanding, what the absence cost the audit, and
    what the Regulations provide - retrieved rather than recited. No treatment
    is recommended, no penalty is proposed and no amount is calculated.
    """
    case = await _require_case(session, case_id)
    found, reason = await determination.prospect(
        session, case_id, request_id, regulation=await _corpus_for(session, case)
    )
    if found is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    return S.DecisionProspectOut(
        request_id=found.request_id,
        request_number=found.request_number,
        days_elapsed=found.days_elapsed,
        items_asked=found.items_asked,
        items_received=found.items_received,
        outstanding=list(found.outstanding),
        reminders=[(n, d) for n, d in found.reminders],
        cost=S.CostOut(
            checks_total=found.cost.checks_total,
            checks_not_run=found.cost.checks_not_run,
            waiting_on=[
                {"document": kind.value, "label": label, "checks": count}
                for kind, label, count in found.cost.waiting_on
            ],
            unmeasured=found.cost.unmeasured,
            statement=found.cost.statement(),
        ),
        provisions=[
            S.ProvisionOut(
                topic=p.topic,
                reference=p.reference,
                title=p.title,
                text=p.text,
                citation_id=p.citation_id,
            )
            for p in found.provisions
        ],
        provisions_note=found.provisions_note,
        already_decided=found.already_decided,
    )


@router.post(
    "/requests/{request_id}/determination",
    response_model=S.DeterminationOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def record_determination(
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.RecordDeterminationBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records the position taken. It does not close the case.

    The case keeps its status: recording what was decided about a request is
    not the same act as concluding an audit, and the auditor moves the case on
    themselves. Nothing here signs anything off and nothing creates a finding.
    """
    case = await _require_case(session, case_id)
    row, reason = await determination.record(
        session,
        case_id,
        request_id,
        basis=payload.basis,
        effect=payload.effect,
        treatment=payload.treatment,
        treatment_note=payload.treatment_note,
        penalty_position=payload.penalty_position,
        penalty_limb=payload.penalty_limb,
        penalty_note=payload.penalty_note,
        citation_ids=payload.citation_ids,
        actor=actor,
        regulation=await _corpus_for(session, case),
    )
    if row is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    await service.record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.CORRESPONDENCE_RECORDED,
        title=f"Determination recorded on request {row.request_id}",
        detail={
            "treatment": row.treatment.value,
            "penalty_position": row.penalty_position.value,
            "days_elapsed": row.days_elapsed,
            "checks_not_run": (row.coverage or {}).get("checks_not_run"),
        },
        actor=actor,
    )
    await session.commit()
    return _determination_out(row)


@router.get("/determinations", response_model=list[S.DeterminationOut])
async def list_determinations(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every position recorded on this case."""
    await _require_case(session, case_id)
    return [_determination_out(row) for row in await determination.for_case(session, case_id)]


@router.post(
    "/completeness/follow-up",
    response_model=S.CorrespondenceOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def draft_completeness_follow_up(
    case_id: uuid.UUID,
    payload: S.DraftFollowUpBody,
    session: AsyncSession = Depends(get_session),
):
    """Drafts a chase letter for exactly what the comparison found outstanding.

    A draft, like every other letter this platform composes: it is the auditor
    who edits it, approves it and sends it. Refused with a reason rather than
    an empty letter where nothing is outstanding, because a chase for nothing
    is the one thing this must never produce.
    """
    await _require_case(session, case_id)
    record, reason = await service.draft_completeness_follow_up(session, case_id, payload)
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    return await service._correspondence_out(session, record)


# ------------------------------------------------------ the taxpayer's reply
@router.post(
    "/completeness/replies",
    response_model=S.ReplyReadingOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def record_taxpayer_reply(
    case_id: uuid.UUID,
    payload: S.RecordReplyBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records what the taxpayer wrote back, and reads it against the open asks.

    Recorded and read in one trip, because an auditor who has just pasted a
    reply in wants to see what was made of it, and a second button between the
    two is a step with no decision in it. The reading is still only a proposal:
    nothing in it reaches the comparison until it is confirmed below.
    """
    case = await _require_case(session, case_id)
    if not payload.body.strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Paste the reply before recording it - there is nothing to read.",
        )

    record = await service.record_taxpayer_reply(
        session,
        case_id,
        subject=payload.subject,
        body=payload.body,
        sender=payload.sender,
        received_at=payload.received_at,
        actor=actor,
    )
    llm, _sink = build_traced_llm_service()
    asks = await reply_review.catalogue(session, case_id)
    reading = await reply_review.propose(
        session,
        case_id,
        record.id,
        agent=TaxpayerReplyAgent(llm),
        case_number=case.case_number,
        asks=asks,
    )
    return reply_review.reading_out(record, reading, asks.labels, asks.states)


@router.get("/completeness/replies", response_model=list[S.ReplyReadingOut])
async def read_reply_review(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every recorded reply, with a model's reading of it proposed if it has none.

    The same gate as the outbound readings, for the same reason: a model can
    quote the taxpayer correctly and still misread which ask they were
    answering, and nothing but an auditor looking at it catches that.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    rows = await reply_review.pending(
        session, case_id, agent=TaxpayerReplyAgent(llm), case_number=case.case_number
    )
    return [
        reply_review.reading_out(row["reply"], row["reading"], row["asks"].labels, row["asks"].states)
        for row in rows
    ]


@router.post("/completeness/replies/{correspondence_id}/reread", response_model=S.ReplyReadingOut)
async def reread_taxpayer_reply(
    case_id: uuid.UUID, correspondence_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    """Asks the model again. A no-op once the reply is confirmed.

    Worth having twice over here. The first attempt may have failed, and the
    list of asks may have grown since - a reply read before its request letter
    was confirmed had less to match against than the same reply read now.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    asks = await reply_review.catalogue(session, case_id)
    try:
        reading = await reply_review.propose(
            session,
            case_id,
            correspondence_id,
            agent=TaxpayerReplyAgent(llm),
            case_number=case.case_number,
            asks=asks,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    reply = await session.get(Correspondence, correspondence_id)
    return reply_review.reading_out(reply, reading, asks.labels, asks.states)


@router.post("/completeness/replies/{correspondence_id}/confirm", response_model=S.ReplyReadingOut)
async def confirm_taxpayer_reply(
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    payload: S.ConfirmReplyReadingBody,
    session: AsyncSession = Depends(get_session),
):
    """Records what the auditor kept after reading the model's proposal.

    This is the act that lets a reply reach the completeness comparison at all.
    An item pointing at an ask that is not on this case is dropped rather than
    stored: a confirmed answer with nothing to sit on would be invisible on
    every screen that matters.
    """
    try:
        reading = await reply_review.confirm(
            session,
            case_id,
            correspondence_id,
            items=[item.model_dump() for item in payload.items],
            notes=[note.model_dump() for note in payload.notes],
            confirmed_by=payload.confirmed_by,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    reply = await session.get(Correspondence, correspondence_id)
    asks = await reply_review.catalogue(session, case_id)
    return reply_review.reading_out(reply, reading, asks.labels, asks.states)


@router.delete("/completeness/replies/{correspondence_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_taxpayer_reply(
    case_id: uuid.UUID, correspondence_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    """Removes a reply filed on the wrong case, with the reading of it."""
    await _require_case(session, case_id)
    record = await session.get(Correspondence, correspondence_id)
    if record is None or record.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="No such reply.")
    if record.kind is not CorrespondenceType.TAXPAYER_REPLY:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="That is a letter to the taxpayer. Delete it from the correspondence screen.",
        )
    await session.delete(record)


def _reply_note_out(note: completeness.ReplyNote) -> S.ReplyNoteOut:
    return S.ReplyNoteOut(note=note.note, quote=note.quote)


def _reply_answer_out(answer: completeness.ReplyAnswer) -> S.ReplyAnswerOut:
    return S.ReplyAnswerOut(
        stance=answer.stance.value,
        stance_label=answer.label,
        quote=answer.quote,
        letter=answer.letter,
    )


def _completeness_out(result: completeness.Completeness) -> S.CompletenessView:
    """The comparison as the screen reads it."""
    return S.CompletenessView(
        asked=[
            S.AskedOut(
                source=item.source.value,
                source_label=_ASK_SOURCE_LABELS[item.source],
                document_kind=item.document_kind.value if item.document_kind else None,
                document_label=(
                    DOCUMENT_KIND_LABELS.get(item.document_kind, "") if item.document_kind else ""
                ),
                what=item.what,
                quote=item.quote,
                origin=item.origin,
                answered_by=list(item.answered_by),
                arrived=item.arrived,
                state=item.state.value,
                state_label=completeness.ASK_STATE_LABELS[item.state],
                key=item.key,
                shape_checked=item.shape_checked,
                shape_basis=item.shape_basis.value,
                replies=[_reply_answer_out(answer) for answer in item.replies],
                layouts=list(item.layouts),
            )
            for item in result.asked
        ],
        gaps=[
            S.GapOut(
                code=gap.code.value,
                headline=gap.headline,
                detail=gap.detail,
                document_kind=gap.document_kind.value if gap.document_kind else None,
                evidence=list(gap.evidence),
                ask_key=gap.ask_key,
            )
            for gap in result.gaps
        ],
        received=list(result.received),
        unplaced_replies=[_reply_answer_out(answer) for answer in result.unplaced_replies],
        notes=[_reply_note_out(note) for note in result.notes],
        basis=S.CompletenessBasisOut(
            letters_recorded=result.basis.letters_recorded,
            letters_confirmed=result.basis.letters_confirmed,
            letters_awaiting_review=result.basis.letters_awaiting_review,
            letters_reason=result.basis.letters_reason,
            quotes_discarded=result.basis.quotes_discarded,
            templates_sent=result.basis.templates_sent,
            templates_read=result.basis.templates_read,
            templates_unreadable=list(result.basis.templates_unreadable),
            request_items=result.basis.request_items,
            request_items_not_sent=result.basis.request_items_not_sent,
            documents_received=result.basis.documents_received,
            replies_recorded=result.basis.replies_recorded,
            replies_confirmed=result.basis.replies_confirmed,
            replies_awaiting_review=result.basis.replies_awaiting_review,
            replies_reason=result.basis.replies_reason,
        ),
        not_run=result.not_run,
    )


@router.post(
    "/correspondence/request",
    response_model=S.CorrespondenceOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def draft_request_correspondence(
    case_id: uuid.UUID, payload: S.DraftRequestBody, session: AsyncSession = Depends(get_session)
):
    """Drafts the letter for a taxpayer request the auditor has already approved.

    The letter lists exactly the approved items - the recommendations behind
    them, the flags behind those, and the internal reasoning throughout, stay
    on the internal side.
    """
    await _require_case(session, case_id)
    record = await service.draft_request_letter(session, case_id, payload)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No request with approved items was found to draft from.",
        )
    return await service._correspondence_out(session, record)


@router.post(
    "/correspondence/findings",
    response_model=S.CorrespondenceOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def draft_findings_correspondence(
    case_id: uuid.UUID, payload: S.DraftFindingsBody, session: AsyncSession = Depends(get_session)
):
    """Drafts the findings letter. Available only once the outcome is finalized."""
    await _require_case(session, case_id)
    finalized = await outcome_service.current_outcome(session, case_id)
    if finalized is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Finalize the investigation before drafting the findings communication.",
        )
    findings = await outcome_service.findings_for(session, case_id)
    record = await service.draft_findings_letter(
        session, case_id, payload, findings, finalized.id, finalized.version
    )
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "None of the findings selected is confirmed, so there is nothing to put to the "
                "taxpayer. A findings letter states what the audit concluded; a potential issue or "
                "one still under investigation is not that yet."
            ),
        )
    return await service._correspondence_out(session, record)


@router.get("/correspondence/public-notice", response_model=S.PublicNoticeProspectOut)
async def read_public_notice_prospect(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """What a notice about this taxpayer could rest on, and whether one may be composed.

    Answered in both directions on purpose. A screen told only "not yet" cannot
    say how far the case has actually got, and what the auditor needs in order
    to get there is the list of requests with no decision recorded against them.
    """
    await _require_case(session, case_id)
    found = await notice.prospect(session, case_id)
    return S.PublicNoticeProspectOut(
        available=found.available,
        reason=found.reason,
        requests=[
            S.NoticeRequestOut(
                request_number=item.request_number,
                sent_on=item.sent_on,
                items_asked=item.items_asked,
                items_outstanding=item.items_outstanding,
                letters=item.letters,
                decided=item.decided,
            )
            for item in found.requests
        ],
        basis=[
            S.NoticeBasisOut(
                request_number=item.request_number,
                decided_on=item.decided_on,
                decided_by=item.decided_by,
            )
            for item in found.basis
        ],
        undecided=list(found.undecided),
        already_drafted=found.already_drafted,
        already_published=found.already_published,
    )


@router.post(
    "/correspondence/public-notice",
    response_model=S.CorrespondenceOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def draft_public_notice(
    case_id: uuid.UUID,
    payload: S.DraftPublicNoticeBody,
    session: AsyncSession = Depends(get_session),
):
    """Composes the notice meant for publication, and files it as a draft.

    A draft, like every letter this platform composes, and nothing is published:
    the platform has no access to any publication channel and does not claim
    one. The row is marked sent when an auditor comes back and says they
    published it, which is the same claim every sent letter on this case makes.
    """
    await _require_case(session, case_id)
    record, reason = await notice.draft(session, case_id, allegation=payload.allegation)
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=reason)
    # No event is recorded here: ``_store_draft`` already writes the
    # CORRESPONDENCE_DRAFTED entry for every letter it files, and a second one
    # from this route would put the same act on the history twice.
    await session.commit()
    return await service._correspondence_out(session, record)


async def _read_uploads(files: list[UploadFile]) -> tuple[list[service.OutboundFile], list[dict]]:
    """Reads each upload into memory, rejecting anything over the size limit.

    A rejected file never discards the rest: the auditor keeps what went
    through and is told exactly which file did not, and why.
    """
    read: list[service.OutboundFile] = []
    rejected: list[dict] = []
    for upload in files:
        filename = upload.filename or "unnamed"
        try:
            data = await upload.read()
            if len(data) > MAX_UPLOAD_BYTES:
                rejected.append(
                    {
                        "filename": filename,
                        "reason": f"'{filename}' exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.",
                    }
                )
                continue
            read.append((filename, upload.content_type or "", data))
        finally:
            await upload.close()
    return read, rejected


@router.post("/correspondence/sent", status_code=http_status.HTTP_201_CREATED)
async def record_sent_correspondence(
    case_id: uuid.UUID,
    actor: Actor,
    subject: str = Form(..., description="The subject line as it was sent"),
    body: str = Form(..., description="The email itself, pasted verbatim"),
    recipient: str = Form(default=""),
    sent_at: datetime | None = Form(default=None),
    kind: CorrespondenceType = Form(default=CorrespondenceType.INFORMATION_REQUEST),
    draft_id: uuid.UUID | None = Form(
        default=None, description="The composed draft this email was written from, if any"
    ),
    files: list[UploadFile] = File(default_factory=list),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Records correspondence the auditor has already sent to the taxpayer.

    The email and whatever went out with it - the blank schedule the taxpayer
    is being asked to fill in, the covering workbook that says which periods -
    filed on the case as one record, so what was asked for can be read beside
    what came back.

    Attachments here went *to* the taxpayer. They are stored and never parsed:
    an empty template reads as the register it templates, and a register with no
    rows would pass every check that examined it.

    ``draft_id`` says the auditor started from a letter the platform composed,
    and that letter becomes this record instead of being left behind as a draft
    of something already sent.
    """
    await _require_case(session, case_id)
    if not subject.strip() or not body.strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An email needs a subject and a body before it can be recorded.",
        )

    uploads, oversized = await _read_uploads(files)
    try:
        record, rejected = await service.record_sent_correspondence(
            session,
            case_id,
            kind=kind,
            subject=subject,
            body=body,
            recipient=recipient,
            sent_at=sent_at,
            files=uploads,
            actor=actor,
            draft_id=draft_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(error)) from error
    return {
        "correspondence": await service._correspondence_out(session, record),
        "rejected": oversized + rejected,
    }


@router.post("/correspondence/translation", response_model=S.TranslationOut)
async def translate_email(
    case_id: uuid.UUID, payload: S.TranslationIn, session: AsyncSession = Depends(get_session)
) -> S.TranslationOut:
    """The email the auditor is writing, in Arabic, for the box to show under it.

    Nothing is stored and nothing is sent: the Arabic goes back to the form,
    where the auditor reads it, edits it and decides whether it goes out. A
    translation whose figures do not match the email's is refused rather than
    returned, with the figures named.
    """
    case = await _require_case(session, case_id)
    llm, _ = build_traced_llm_service()
    result = await translate_to_arabic(
        EmailTranslationAgent(llm), case_number=case.case_number, text=payload.text
    )
    return S.TranslationOut(translated=result.translated, arabic=result.arabic, reason=result.reason)


@router.post("/correspondence/{correspondence_id}/attachments", status_code=http_status.HTTP_201_CREATED)
async def attach_to_correspondence(
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    files: list[UploadFile] = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Adds a file to correspondence already on the record."""
    await _require_case(session, case_id)
    uploads, oversized = await _read_uploads(files)
    record, rejected = await service.add_correspondence_attachments(
        session, case_id, correspondence_id, uploads
    )
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Correspondence not found.")
    return {
        "correspondence": await service._correspondence_out(session, record),
        "rejected": oversized + rejected,
    }


@router.delete(
    "/correspondence/{correspondence_id}/attachments/{document_id}",
    response_model=S.CorrespondenceOut,
)
async def detach_from_correspondence(
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    document_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
):
    """Removes one attachment, and the file with it where nothing else sent it."""
    await _require_case(session, case_id)
    record = await service.remove_correspondence_attachment(session, case_id, correspondence_id, document_id)
    if record is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Correspondence not found.")
    return await service._correspondence_out(session, record)


@router.delete("/correspondence/{correspondence_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_correspondence(
    case_id: uuid.UUID, correspondence_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> Response:
    """Removes a letter the auditor recorded, or a draft they put down.

    A draft the platform composed and the auditor then sent is not deletable.
    It is both a step the audit took and what the taxpayer was told, and
    removing it would rewrite the record of an email that has already gone.
    """
    await _require_case(session, case_id)
    if not await service.delete_correspondence_record(session, case_id, correspondence_id):
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="No correspondence with that id can be removed from this case.",
        )
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)


@router.patch("/correspondence/{correspondence_id}", response_model=S.CorrespondenceOut)
async def edit_correspondence(
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    payload: S.CorrespondenceUpdate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Saves the auditor's edits, or approves the letter.

    Approving records that the auditor is satisfied with the wording. The
    platform never sends it.
    """
    payload.approved_by = actor  # the caller's claim is not evidence
    await _require_case(session, case_id)
    record = await service.update_correspondence(session, correspondence_id, payload)
    if record is None or record.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Correspondence not found.")
    return await service._correspondence_out(session, record)


# -------------------------------------- recommendations the auditor changes
@router.post(
    "/recommendations",
    response_model=S.RecommendationOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def add_recommendation(
    case_id: uuid.UUID, payload: S.RecommendationCreate, session: AsyncSession = Depends(get_session)
):
    """Adds an item the system did not propose."""
    await _require_case(session, case_id)
    record = await service.create_recommendation(session, case_id, payload)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Run an investigation round before adding evidence requests.",
        )
    view = await service.evidence_view(session, case_id, None)
    return next(item for item in view.recommendations if item.id == record.id)


@router.delete("/recommendations/{recommendation_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def remove_recommendation(
    case_id: uuid.UUID, recommendation_id: uuid.UUID, session: AsyncSession = Depends(get_session)
):
    """Removes an auditor-added item; a system one is rejected and kept on record."""
    await _require_case(session, case_id)
    if not await service.delete_recommendation(session, recommendation_id):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")


# ------------------------------------------ tab 7: the investigation outcome
@router.get("/outcome", response_model=S.OutcomeView)
async def read_outcome(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The consolidated position, and what stands between it and finalization."""
    await _require_case(session, case_id)
    return await outcome_service.build(session, case_id)


@router.post("/outcome/finalize", status_code=http_status.HTTP_201_CREATED)
async def finalize_investigation(
    case_id: uuid.UUID, payload: S.FinalizeBody, session: AsyncSession = Depends(get_session)
) -> dict:
    """Freezes the outcome the report will be built from.

    Warnings are returned unacknowledged the first time so the auditor sees
    what is outstanding. They never block: an auditor may conclude an audit
    with evidence still missing, and what was outstanding is recorded.
    """
    case = await _require_case(session, case_id)
    record, warnings = await outcome_service.finalize(session, case_id, payload)
    if record is None and warnings:
        return {
            "finalized": False,
            "requires_confirmation": True,
            "warnings": [w.model_dump(mode="json") for w in warnings],
        }
    if record is None:
        # Three different situations reach here and only one of them is that
        # the outcome is already frozen. Saying so for all of them tells an
        # auditor with twenty-seven open Criticals that their work is finished,
        # which is the opposite of what is happening - so the reason is read
        # back from the position rather than assumed.
        view = await outcome_service.build(session, case_id)
        if view.blockers:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail=(
                    "This investigation cannot be finalized yet: "
                    + " ".join(blocker.message for blocker in view.blockers)
                ),
            )
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="This investigation is already finalized.",
        )

    # Finalizing moves the case to its reporting stage.
    await services.advance_status_for_report(session, case)
    return {
        "finalized": True,
        "version": record.version,
        "finalized_by": record.finalized_by,
        "finalized_at": record.finalized_at.isoformat(),
        "unresolved": record.unresolved,
    }


@router.post("/outcome/reopen", status_code=http_status.HTTP_201_CREATED)
async def reopen_investigation(
    case_id: uuid.UUID, payload: S.ReopenBody, session: AsyncSession = Depends(get_session)
) -> dict:
    """Reopens for further work. The finalized version is retained, not edited."""
    await _require_case(session, case_id)
    record = await outcome_service.reopen(session, case_id, payload)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="There is no finalized investigation to reopen.",
        )
    return {"reopened": True, "retained_version": record.version}


@router.get("/findings", response_model=list[S.FindingOut])
async def read_findings(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every finding on the case, whichever route it took onto the file."""
    await _require_case(session, case_id)
    return await outcome_service.findings_for(session, case_id)


@router.post("/findings", response_model=S.FindingOut, status_code=http_status.HTTP_201_CREATED)
async def add_finding(
    case_id: uuid.UUID,
    payload: S.FindingCreate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Records a finding the auditor found themselves.

    Nothing here is derived from a rule, so nothing here claims to be: the
    finding is stored as auditor-added and carries the name of whoever wrote
    it. A title and a description are the only things required - a VAT impact
    they have not worked out yet is left unset, because zero is a measurement
    and "not established" is not.
    """
    await _require_case(session, case_id)
    if not payload.title.strip() or not payload.statement.strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A finding needs a title and a description.",
        )
    payload.created_by = actor  # the caller's claim about who they are is not evidence
    try:
        record = await service.create_finding(session, case_id, payload)
    except service.NothingToConfirm as refused:
        # A check that could not look has nothing to confirm. Refused with the
        # reason rather than recorded, because both the report and the letter
        # present a finding as something the audit established.
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused)
        ) from refused
    findings = await outcome_service.findings_for(session, case_id)
    return next(f for f in findings if f.id == record.id)


@router.patch("/findings/{finding_id}", response_model=S.FindingOut)
async def edit_finding(
    case_id: uuid.UUID,
    finding_id: uuid.UUID,
    payload: S.FindingUpdate,
    session: AsyncSession = Depends(get_session),
):
    """The auditor's wording and figures, which the system never overwrites."""
    await _require_case(session, case_id)
    record = await service.update_finding(session, finding_id, payload)
    if record is None or record.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Finding not found.")
    findings = await outcome_service.findings_for(session, case_id)
    return next(f for f in findings if f.id == finding_id)


async def _auditor_finding(session: AsyncSession, case_id: uuid.UUID, finding_id: uuid.UUID) -> Finding:
    """One finding the auditor wrote, or a 404/409 saying why not.

    A system-confirmed finding is refused rather than silently accepted: it is
    the record of a decision on a flag, and attaching files to it or deleting
    it would edit that record from the side.
    """
    record = await session.get(Finding, finding_id)
    if record is None or record.case_id != case_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Finding not found.")
    if record.origin is not FindingOrigin.AUDITOR_ADDED:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                "This finding was confirmed from an audit flag. It is edited through its wording "
                "and figures, and reversed by deciding the flag again."
            ),
        )
    return record


@router.delete("/findings/{finding_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def remove_finding(
    case_id: uuid.UUID,
    finding_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
):
    """Removes a finding the auditor wrote. A confirmed one is refused."""
    await _require_case(session, case_id)
    record = await _auditor_finding(session, case_id, finding_id)
    await service.delete_finding(session, record)


# ------------------------------------------------- tab 8: the audit report
@router.get("/report/templates", response_model=list[S.TemplateOut])
async def read_templates(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The report structures available. A supplied template is used as given."""
    await _require_case(session, case_id)
    return await report_service.templates(session)


@router.get("/report", response_model=S.ReportOut | None)
async def read_report(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The current draft report, or nothing if none has been generated."""
    await _require_case(session, case_id)
    record = await report_service.latest(session, case_id)
    if record is None:
        return None
    version = await service.outcome_version_for(session, record.outcome_id)
    return report_service.to_out(record, version)


@router.post("/report", response_model=S.ReportOut, status_code=http_status.HTTP_201_CREATED)
async def draft_report(
    case_id: uuid.UUID, payload: S.ReportDraftBody, session: AsyncSession = Depends(get_session)
):
    """Populates the template from the finalized outcome.

    Refused before finalization: a report generated from live analysis would
    carry flags the auditor has not decided on, and issues later resolved.
    """
    case = await _require_case(session, case_id)
    finalized = await outcome_service.current_outcome(session, case_id)
    if finalized is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Finalize the investigation before drafting the audit report.",
        )
    # The penalty is recorded, not demanded. Generating the report is the whole
    # of what this button does, and the position defaults to "to be determined"
    # - which is a real answer rather than a missing one. An auditor who has not
    # settled the penalty yet is the ordinary case at the point a draft is
    # wanted, and a screen that refused them a report until they had is a screen
    # that gets a position picked to make it stop asking.
    #
    # A penalty that does not hold together - a referral naming no amount, an
    # amount beside a position that is not one - is still stored exactly as the
    # auditor gave it. What it does not do is reach the document: ``draft``
    # withholds it and the field says which half does not hold. Refusing the
    # whole report over it confused two things, and only one of them was ever
    # about what a document says.
    extras = await service.report_extras(session, case_id, finalized.round_number)
    record = await report_service.draft(
        session,
        case,
        finalized,
        template_key=payload.template_key,
        extras=extras,
        penalty_position=payload.penalty_position,
        penalty_amount=payload.penalty_amount,
        penalty_reason=payload.penalty_reason,
    )
    withheld = report_service.check_penalty(
        record.penalty_position, record.penalty_amount, record.penalty_reason
    )
    await service.record_event(
        session,
        case_id=case_id,
        round_number=finalized.round_number,
        event_type=EventType.REPORT_DRAFTED,
        title=f"Audit report drafted from outcome version {finalized.version}",
        detail={
            "template": record.template_key,
            "version": record.version,
            # On the event rather than only on the report, because the question
            # asked afterwards is who set this and when - and an event log that
            # records a report being generated and not what it said about the
            # penalty answers half of it.
            "penalty_position": record.penalty_position.value,
            "penalty_amount": str(record.penalty_amount) if record.penalty_amount is not None else "",
            "penalty_reason": record.penalty_reason,
            # Said on the record where it happened, because a penalty an auditor
            # set and a report that does not state it is exactly the kind of
            # difference somebody asks about later.
            **({"penalty_withheld": withheld} if withheld else {}),
        },
    )
    return report_service.to_out(record, finalized.version)


@router.patch("/report", response_model=S.ReportOut)
async def edit_report(
    case_id: uuid.UUID,
    payload: S.ReportUpdate,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """One edited field, or an approval. The draft is the auditor's to change."""
    await _require_case(session, case_id)
    record = await report_service.latest(session, case_id)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="No audit report has been drafted."
        )

    # A refusal is the auditor's to see and fix, not a server fault: the value
    # they typed will not read as what the field carries, and the message says
    # which. Writing it anyway is how a sentence ends up in a date on a signed
    # report looking exactly like a date somebody established.
    try:
        changed = report_service.apply_edit(record, payload)
    except report_service.FieldRejected as refusal:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refusal)
        ) from refusal
    approving = payload.status is ReportStatus.APPROVED
    if payload.status is not None:
        record.status = payload.status
    if approving:
        record.approved_by = actor
        record.approved_at = datetime.now(UTC)
    await session.flush()

    if changed or payload.status is not None:
        await service.record_event(
            session,
            case_id=case_id,
            event_type=EventType.REPORT_APPROVED if approving else EventType.REPORT_UPDATED,
            title="Audit report approved" if approving else "Audit report edited",
            detail={"section": payload.section_key, "block": payload.block_key},
            actor=actor,
        )
    version = await service.outcome_version_for(session, record.outcome_id)
    return report_service.to_out(record, version)


@router.get("/report/export", response_class=Response)
async def export_report(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """The draft as a Word document, written into the supplied template.

    The template's own structure and formatting come through unchanged - this
    fills its value cells rather than producing a document of our own.
    """
    case = await _require_case(session, case_id)
    record = await report_service.latest(session, case_id)
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Draft the audit report before exporting it.",
        )
    try:
        data = report_service.export_docx(record)
    except docx_template.TemplateError as error:
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    filename = report_service.export_filename(record, case.case_number)
    await service.record_event(
        session,
        case_id=case_id,
        event_type=EventType.REPORT_UPDATED,
        title="Audit report exported to Word",
        detail={"filename": filename, "version": record.version},
    )
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ------------------------------------------- one page, six groups (option B)
def _detail_out(detail) -> object | None:
    """The panel's middle block, in the shape its discriminator names.

    One mapping rather than six branches at the call site, so a detail added to
    the page service reaches the wire by being added here and nowhere else.
    """
    if detail is None:
        return None
    kind = detail.kind
    if kind is findings_page.DetailKind.ROWS:
        return S.RowsOut(
            columns=list(detail.columns),
            rows=[list(row) for row in detail.rows],
            total=detail.total,
        )
    if kind is findings_page.DetailKind.COMPARISON:
        return S.ComparisonOut(
            corners=[S.CornerOut.model_validate(c) for c in detail.corners],
            edges=[S.EdgeOut.model_validate(e) for e in detail.edges],
            measures=detail.measures,
            means=detail.means,
            explains=list(detail.explains),
        )
    if kind is findings_page.DetailKind.COVERAGE:
        return S.CoverageOut(
            reached=detail.reached,
            lines=[tuple(line) for line in detail.lines],
            cost=[tuple(entry) for entry in detail.cost],
        )
    if kind is findings_page.DetailKind.READING:
        return S.ReadingDetailOut(
            asking=detail.asking,
            population=detail.population,
            feeds=detail.feeds,
            document=detail.document,
            article=detail.article,
            instrument=detail.instrument,
            awaiting=detail.awaiting,
            settled=detail.settled,
            answers=[S.ReadingAnswer.model_validate(a) for a in detail.answers],
            unavailable_reason=detail.unavailable_reason,
        )
    if kind is findings_page.DetailKind.ENQUIRY:
        return S.EnquiryOut(
            statement=detail.statement,
            prediction=detail.prediction,
            legs=[S.EnquiryLegOut.model_validate(leg) for leg in detail.legs],
            state=detail.state,
            state_reason=detail.state_reason,
        )
    return S.LimitationOut(
        statement=detail.statement,
        consequence=detail.consequence,
        document=detail.document,
        covers=detail.covers,
        suppresses=detail.suppresses,
        qualifies=list(detail.qualifies),
    )


def _item_out(item: findings_page.Item) -> S.FindingItemOut:
    return S.FindingItemOut(
        key=item.key,
        source=str(item.source),
        kind=str(item.kind),
        state=str(item.state),
        title=item.title,
        subtitle=item.subtitle,
        reference=item.reference,
        grade=S.GradeOut(
            severity=item.grade.severity,
            band=str(item.grade.band),
            certainty=str(item.grade.certainty),
            share=item.grade.share,
            tax_at_risk=item.grade.tax_at_risk,
            coverage=item.grade.coverage,
            capped=item.grade.capped,
            rested_on=list(item.grade.rested_on),
            held_back=item.grade.held_back,
            ungraded_because=item.grade.ungraded_because,
            because=list(item.grade.because),
        ),
        advice=(
            None
            if item.advice is None
            else S.AdviceOut(
                action=item.advice.action, because=item.advice.because, document=item.advice.document
            )
        ),
        at_stake=item.at_stake,
        measures=item.measures,
        settles_it=list(item.settles_it),
        rested_on=list(item.rested_on),
        documents=list(item.documents),
        shows=_detail_out(item.detail),
    )


@router.get("/findings-page", response_model=S.FindingsPageOut)
async def read_findings_page(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
) -> S.FindingsPageOut:
    """Everything the round produced, in six groups and one shape.

    A second presentation of what the analysis sections already show, drawn
    from the same services. It adds nothing to the case and removes nothing
    from it: what is new is the grade, the recommended action and the grouping,
    and all three are computed from what the round already recorded.
    """
    await _require_case(session, case_id)
    page = await findings_page.build(session, case_id, round)
    return S.FindingsPageOut(
        round_number=page.round_number,
        net_vat=page.net_vat,
        groups=[
            S.FindingGroupOut(
                source=str(group.source),
                label=group.label,
                blurb=group.blurb,
                items=[_item_out(item) for item in group.items],
                tax_at_risk=group.tax_at_risk,
            )
            for group in page.groups
        ],
        tax_at_risk=page.tax_at_risk,
        counts=page.counts,
    )


def _register_part_out(part) -> S.RegisterPartOut:
    return S.RegisterPartOut(
        kind=part.kind.value,
        key=part.key,
        source=part.source.value,
        source_label=register.SOURCE_LABELS[part.source],
        title=part.title,
        summary=part.summary,
        reference=part.reference,
        severity=part.severity,
        amount=part.amount,
        vat=part.vat,
        state=part.state,
        bucket=part.bucket.value,
        decided=part.decided,
        below=part.below,
        live=part.live,
        derived=part.derived,
        note=part.note,
        ids=dict(part.ids),
        actions=[action.value for action in part.actions],
        workbench=part.workbench,
    )


def _register_item_out(item) -> S.RegisterItemOut:
    amount, vat, live = item.figure
    return S.RegisterItemOut(
        key=item.key,
        kind=item.kind.value,
        bucket=item.bucket.value,
        bucket_label=register.BUCKET_LABELS[item.bucket],
        why=item.why,
        below=item.below,
        sources=[source.value for source in item.sources],
        source_labels=[register.SOURCE_LABELS[source] for source in item.sources],
        title=item.lead.title,
        summary=item.lead.summary,
        reference=item.lead.reference,
        severity=item.severity,
        amount=amount,
        vat=vat,
        live=live,
        derived=item.lead.derived,
        position=item.key in register.POSITION_CAUSES,
        actions=[action.value for action in item.lead.actions],
        workbench=item.lead.workbench,
        parts=[_register_part_out(part) for part in item.parts],
    )


@router.get("/register", response_model=S.RegisterOut)
async def read_register(
    case_id: uuid.UUID, round: int | None = RoundParam, session: AsyncSession = Depends(get_session)
) -> S.RegisterOut:
    """Everything the case raised, one item per cause, in one list.

    The Findings section's list. Every output any part of the platform produced
    - issues, platform checks, rulebook exceptions, differences, observations,
    readings, findings - is an item or a part of one, under the threshold, in
    the limits band, or set aside with the reason; the ledger says which.
    """
    await _require_case(session, case_id)
    built = await register.build(session, case_id, round)
    accounted: dict[str, int] = {}
    for entry in built.ledger:
        accounted[entry.placed] = accounted.get(entry.placed, 0) + 1
    return S.RegisterOut(
        round_number=built.round_number,
        net_vat=built.net_vat,
        threshold=built.threshold,
        items=[_register_item_out(item) for item in built.items],
        below=[_register_item_out(item) for item in built.below],
        limits=[_register_part_out(part) for part in built.limits],
        determinations=built.determinations,
        counts=built.counts,
        totals=built.totals,
        accounted=accounted,
        ledger=[
            S.RegisterEntryOut(output=e.output, ref=e.ref, placed=e.placed, item=e.item, reason=e.reason)
            for e in built.ledger
        ],
        bucket_labels={bucket.value: label for bucket, label in register.BUCKET_LABELS.items()},
        source_labels={source.value: label for source, label in register.SOURCE_LABELS.items()},
    )


@router.post("/register/decision", response_model=S.RegisterDecisionOut)
async def decide_register_item(
    case_id: uuid.UUID,
    payload: S.RegisterDecisionBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> S.RegisterDecisionOut:
    """One decision on one part of a register item.

    Written through the record the item already has - an issue decision, an
    observation's lifecycle, a rulebook disposition, a finding - so the register
    and the Analysis screen that owns the item cannot disagree about it.
    """
    await _require_case(session, case_id)
    try:
        recorded = await register_actions.decide(
            session, case_id, payload.part_key, payload.action, payload.reason, actor
        )
    except register_actions.NotDecidable as refused:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(refused)) from refused
    except ValueError as malformed:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(malformed)
        ) from malformed
    return S.RegisterDecisionOut(recorded=recorded)


class SupplierKeysBody(S.Model):
    """The suppliers whose proposals the auditor agrees, as they stand."""

    keys: list[str]


class SupplierAnswerBody(S.Model):
    """The auditor's own answer for one supplier."""

    key: str
    #: ENGAGES (goods from abroad), NOT_ENGAGED, or UNCLEAR.
    label: str
    reason: str = ""


class SupplierAnswersBody(S.Model):
    """The auditor's own answer for several suppliers at once: a pile."""

    keys: list[str]
    #: ENGAGES (goods from abroad), NOT_ENGAGED, or UNCLEAR.
    label: str
    reason: str = ""


@router.get("/imports/suppliers")
async def read_import_suppliers(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Every supplier on the purchase records, what its lines say, and what it was read as.

    Reads nothing. The suppliers are read before a round where the case holds
    customs declarations, and on request below; opening the screen is not a
    reason to call a model.
    """
    await _require_case(session, case_id)
    return await import_suppliers.view(session, case_id)


@router.post("/imports/suppliers/read")
async def read_import_suppliers_now(case_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Puts every supplier nothing has answered for to the model, now.

    Never over an answer already held - see :func:`import_suppliers.propose`.
    """
    case = await _require_case(session, case_id)
    llm, _sink = build_traced_llm_service()
    outcome = await import_suppliers.propose(
        session, case_id, agent=ImportSupplierAgent(llm), case_number=case.case_number
    )
    await session.commit()
    return {**await import_suppliers.view(session, case_id), "outcome": outcome}


@router.post("/imports/suppliers/confirm")
async def confirm_import_suppliers(
    case_id: uuid.UUID,
    payload: SupplierKeysBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """Agrees the proposals for these suppliers, as they stand, as the caller."""
    await _require_case(session, case_id)
    changed = await import_suppliers.confirm(session, case_id, payload.keys, by=actor)
    await session.commit()
    return {**await import_suppliers.view(session, case_id), "changed": changed}


@router.post("/imports/suppliers/answer")
async def answer_import_supplier(
    case_id: uuid.UUID,
    payload: SupplierAnswerBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor's own answer for one supplier, recorded as theirs and agreed."""
    await _require_case(session, case_id)
    try:
        label = Label(payload.label)
    except ValueError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The answer is one of ENGAGES, NOT_ENGAGED or UNCLEAR.",
        ) from error
    if label is Label.EXCLUDED:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The answer is one of ENGAGES, NOT_ENGAGED or UNCLEAR.",
        )
    try:
        await import_suppliers.answer(session, case_id, payload.key, label, by=actor, reason=payload.reason)
    except LookupError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    await session.commit()
    return await import_suppliers.view(session, case_id)


@router.post("/imports/suppliers/answers")
async def answer_import_suppliers(
    case_id: uuid.UUID,
    payload: SupplierAnswersBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """One answer for a pile of suppliers, recorded for each as theirs and agreed."""
    await _require_case(session, case_id)
    try:
        label = Label(payload.label)
    except ValueError:
        label = None
    if label is None or label is Label.EXCLUDED:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The answer is one of ENGAGES, NOT_ENGAGED or UNCLEAR.",
        )
    try:
        changed = await import_suppliers.answer_all(
            session, case_id, list(dict.fromkeys(payload.keys)), label, by=actor, reason=payload.reason
        )
    except LookupError as error:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    await session.commit()
    return {**await import_suppliers.view(session, case_id), "changed": changed}
