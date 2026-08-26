"""Read and write operations behind the investigation workspace."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from ..domain.documents import (
    ATTACHABLE_KINDS,
    CORE_PACK,
    DOCUMENT_KIND_LABELS,
    DocumentKind,
    DocumentPack,
    ValidationStatus,
)
from ..domain.money import MaterialityPolicy, quantise
from ..models import AuditCase, CaseDocument, Taxpayer
from . import correspondence as corr
from . import schemas as S
from .enums import (
    AuditorDecision,
    CorrespondenceStatus,
    CorrespondenceType,
    DatasetKind,
    EventType,
    FlagStatus,
    RecommendationOrigin,
    RecommendationStatus,
    RequestItemStatus,
    RequestStatus,
    RuleCategory,
    RuleStatus,
)
from .ingestion import DOCUMENT_TO_DATASET
from .models import (
    AuditFlag,
    Correspondence,
    Dataset,
    EvidenceRecommendation,
    EvidenceSubmission,
    Finding,
    FlagDecision,
    FlagNarrative,
    FlagState,
    InvestigationEvent,
    InvestigationOutcome,
    InvestigationRound,
    PackSheet,
    RecommendationSample,
    Reconciliation,
    RegulatoryCitation,
    RequestItem,
    RuleException,
    RuleResult,
    TaxpayerRequest,
)

#: Which dataset each attachable kind produces, for the pack view.
_SLOT_DATASETS = {kind: dataset for kind, dataset in DOCUMENT_TO_DATASET.items() if kind in ATTACHABLE_KINDS}


async def _current_dataset(session: AsyncSession, case_id: uuid.UUID, kind: DatasetKind) -> Dataset | None:
    return await session.scalar(
        select(Dataset).where(Dataset.case_id == case_id, Dataset.kind == kind, Dataset.is_current.is_(True))
    )


async def resolve_round(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> InvestigationRound | None:
    query = select(InvestigationRound).where(InvestigationRound.case_id == case_id)
    if round_number is not None:
        query = query.where(InvestigationRound.round_number == round_number)
    return await session.scalar(query.order_by(InvestigationRound.round_number.desc()).limit(1))


# ------------------------------------------------------------ tab 1: data
async def summary(session: AsyncSession, case_id: uuid.UUID) -> S.InvestigationSummary:
    """The pack as it stands: every worksheet attached, grouped by what it is.

    The three core kinds always appear, because their absence is what the
    readiness message has to explain. Everything else appears only once
    something has been assigned to it, so the tab reflects this case rather
    than a fixed list of slots.
    """
    sheets = (
        (
            await session.execute(
                select(PackSheet, CaseDocument)
                .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
                .where(PackSheet.case_id == case_id, CaseDocument.superseded_by.is_(None))
                .order_by(CaseDocument.uploaded_at, CaseDocument.filename, PackSheet.position)
            )
        )
        .tuples()
        .all()
    )

    grouped: dict[DocumentKind, list[tuple[PackSheet, CaseDocument]]] = {}
    unassigned: list[S.PackSheetOut] = []
    for sheet, document in sheets:
        if sheet.document_kind is None or not sheet.included:
            unassigned.append(_sheet_out(sheet, document))
            continue
        grouped.setdefault(sheet.document_kind, []).append((sheet, document))

    ordered = [*CORE_PACK, *(k for k in ATTACHABLE_KINDS if k not in CORE_PACK and k in grouped)]
    slots: list[S.PackSlot] = []
    available: list[str] = []

    for kind in ordered:
        held = grouped.get(kind, [])
        analysed = kind in _SLOT_DATASETS
        if not held:
            slots.append(
                S.PackSlot(
                    document_kind=kind,
                    label=DOCUMENT_KIND_LABELS[kind],
                    status=ValidationStatus.NOT_UPLOADED,
                    core=kind in CORE_PACK,
                    analysed=analysed,
                )
            )
            continue

        available.append(kind.value)
        dataset = await _current_dataset(session, case_id, _SLOT_DATASETS[kind]) if analysed else None
        parsed_rows = {
            (source.get("document_id"), source.get("sheet_name")): source.get("rows")
            for source in (dataset.sources or [] if dataset else [])
        }
        mappings = [
            {"field": m.field, "source_header": m.source_header, "confidence": float(m.confidence)}
            for m in (dataset.mappings if dataset else [])
        ]
        # The slot is as healthy as its unhealthiest sheet.
        statuses = [document.validation_status for _, document in held]
        status = (
            ValidationStatus.ERROR
            if ValidationStatus.ERROR in statuses
            else ValidationStatus.PROCESSING
            if ValidationStatus.PROCESSING in statuses
            else statuses[0]
        )
        first_sheet, first_document = held[0]

        slots.append(
            S.PackSlot(
                document_kind=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                status=status,
                core=kind in CORE_PACK,
                analysed=analysed,
                sheets=[
                    _sheet_out(sheet, document, parsed_rows.get((str(document.id), sheet.sheet_name)))
                    for sheet, document in held
                ],
                document_id=first_document.id,
                dataset_id=dataset.id if dataset else None,
                filename=first_document.filename,
                uploaded_at=first_document.uploaded_at,
                period_from=dataset.period_from if dataset else None,
                period_to=dataset.period_to if dataset else None,
                parse_status=dataset.parse_status if dataset else None,
                parse_error=dataset.parse_error if dataset else None,
                invoice_count=dataset.row_count if dataset and kind is not DocumentKind.VAT_RETURN else None,
                total_amount=dataset.total_amount if dataset else None,
                total_vat=dataset.total_vat if dataset else None,
                missing_fields=list(dataset.missing_fields or []) if dataset else [],
                skipped_rows=len(dataset.skipped_rows or []) if dataset else 0,
                mapping_confidence=mappings,
            )
        )
        del first_sheet

    evidence = await _additional_evidence(session, case_id)
    rounds = [
        S.RoundSummary.model_validate(r, from_attributes=True)
        for r in (
            await session.execute(
                select(InvestigationRound)
                .where(InvestigationRound.case_id == case_id)
                .order_by(InvestigationRound.round_number)
            )
        ).scalars()
    ]

    return S.InvestigationSummary(
        pack=slots,
        unassigned=unassigned,
        kind_options=[
            S.DocumentKindOption(
                value=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                core=kind in CORE_PACK,
                analysed=kind in _SLOT_DATASETS,
            )
            for kind in ATTACHABLE_KINDS
        ],
        additional_evidence=evidence,
        rounds=rounds,
        latest_round=rounds[-1].round_number if rounds else None,
        readiness=_readiness(available, bool(evidence), len(unassigned)),
    )


def _sheet_out(sheet: PackSheet, document: CaseDocument, parsed_rows: int | None = None) -> S.PackSheetOut:
    return S.PackSheetOut(
        id=sheet.id,
        document_id=document.id,
        filename=document.filename,
        sheet_name=sheet.sheet_name,
        uploaded_at=document.uploaded_at,
        data_rows=sheet.data_rows,
        parsed_rows=parsed_rows,
        document_kind=sheet.document_kind,
        kind_label=DOCUMENT_KIND_LABELS.get(sheet.document_kind) if sheet.document_kind else None,
        detected_kind=sheet.detected_kind,
        detected_label=DOCUMENT_KIND_LABELS.get(sheet.detected_kind) if sheet.detected_kind else None,
        detection_confidence=float(sheet.detection_confidence)
        if sheet.detection_confidence is not None
        else None,
        detection_reason=sheet.detection_reason,
        alternatives=list(sheet.alternatives or []),
        assigned_by=sheet.assigned_by.value,
        included=sheet.included,
        analysed=sheet.document_kind in _SLOT_DATASETS if sheet.document_kind else False,
    )


def _readiness(available: list[str], has_evidence: bool, unassigned: int = 0) -> dict:
    """States plainly which analyses will run and which will be skipped.

    The pack takes any workbook, so the message reports what is attached rather
    than counting against a fixed list - but the two reconciliations still need
    the return and a register, and saying so is the point of this line.
    """
    has_return = DocumentKind.VAT_RETURN.value in available
    has_sales = DocumentKind.SALES_REGISTER.value in available
    has_purchases = DocumentKind.PURCHASE_REGISTER.value in available

    will_run, will_skip = [], []
    (will_run if has_return else will_skip).append("VAT return validation")
    (will_run if has_sales else will_skip).append("Sales register validation")
    (will_run if has_purchases else will_skip).append("Purchase register validation")
    (will_run if has_return and has_sales else will_skip).append("Sales reconciliation")
    (will_run if has_return and has_purchases else will_skip).append("Purchase reconciliation")
    core = [k for k in CORE_PACK if k.value in available]
    extra = len(available) - len(core)
    # Evidence-enabled rules read the supporting datasets, wherever those came
    # from: attached to the pack by the auditor, or received against a request.
    (will_run if has_evidence or extra else will_skip).append("Evidence-enabled analysis")
    if not available:
        message = "Attach any Excel workbooks to begin - the engine reads each sheet and says what it holds."
    else:
        parts = [f"{len(core)} of the 3 core documents"]
        if extra:
            parts.append(f"{extra} further dataset{'' if extra == 1 else 's'}")
        message = " and ".join(parts) + " attached."
    if unassigned == 1:
        message += " 1 sheet still needs a kind."
    elif unassigned:
        message += f" {unassigned} sheets still need a kind."

    return {
        "can_run": bool(available),
        "present": available,
        "unassigned": unassigned,
        "will_run": will_run,
        "will_skip": will_skip,
        "message": message,
    }


async def _additional_evidence(session: AsyncSession, case_id: uuid.UUID) -> list[S.EvidenceDocument]:
    documents = (
        (
            await session.execute(
                select(CaseDocument)
                .where(CaseDocument.case_id == case_id, CaseDocument.pack == DocumentPack.ADDITIONAL)
                .order_by(CaseDocument.uploaded_at.desc())
            )
        )
        .scalars()
        .all()
    )

    entries: list[S.EvidenceDocument] = []
    for document in documents:
        submission = await session.scalar(
            select(EvidenceSubmission).where(EvidenceSubmission.document_id == document.id)
        )
        request_number, flags = None, []
        if submission is not None:
            item = await session.get(RequestItem, submission.request_item_id)
            if item is not None:
                request = await session.get(TaxpayerRequest, item.request_id)
                request_number = request.request_number if request else None
                if item.flag_id:
                    flag = await session.get(AuditFlag, item.flag_id)
                    if flag:
                        flags = [flag.title]
        dataset = await session.scalar(select(Dataset).where(Dataset.document_id == document.id))
        entries.append(
            S.EvidenceDocument(
                id=document.id,
                document_kind=document.document_kind,
                kind_label=DOCUMENT_KIND_LABELS.get(document.document_kind, document.document_kind.value),
                filename=document.filename,
                uploaded_at=document.uploaded_at,
                validation_status=document.validation_status,
                sufficiency=submission.sufficiency if submission else None,
                request_number=request_number,
                related_flags=flags,
                row_count=dataset.row_count if dataset else None,
            )
        )
    return entries


# ------------------------------------------- tab 2: validation & calculations
_SECTIONS = (
    ("vat_return", "VAT Return", RuleCategory.VAT_RETURN, DatasetKind.VAT_RETURN),
    ("sales", "Sales Register", RuleCategory.SALES, DatasetKind.SALES_REGISTER),
    ("purchase", "Purchase Register", RuleCategory.PURCHASE, DatasetKind.PURCHASE_REGISTER),
    ("evidence", "Additional Evidence", RuleCategory.EVIDENCE, None),
)


async def validation(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> S.ValidationView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.ValidationView(round_number=0, sections=[], totals={})

    results = (
        (
            await session.execute(
                select(RuleResult).where(RuleResult.round_id == round_.id).order_by(RuleResult.rule_code)
            )
        )
        .scalars()
        .all()
    )

    sections: list[S.ValidationSection] = []
    for key, label, category, dataset_kind in _SECTIONS:
        subset = [r for r in results if r.category is category]
        # Reconciliation and analytical results are shown on their own tabs.
        if not subset:
            continue
        dataset = await _current_dataset(session, case_id, dataset_kind) if dataset_kind else None
        analysed = max((r.records_evaluated for r in subset), default=0)
        sections.append(
            S.ValidationSection(
                key=key,
                label=label,
                available=any(r.status is not RuleStatus.NOT_RUN for r in subset),
                records_analysed=dataset.row_count if dataset else analysed,
                passed=sum(1 for r in subset if r.status is RuleStatus.PASSED),
                warnings=sum(1 for r in subset if r.status is RuleStatus.WARNING),
                exceptions=sum(1 for r in subset if r.status is RuleStatus.EXCEPTION),
                not_run=sum(1 for r in subset if r.status is RuleStatus.NOT_RUN),
                results=[S.RuleResultOut.model_validate(r, from_attributes=True) for r in subset],
            )
        )

    return S.ValidationView(round_number=round_.round_number, sections=sections, totals=round_.summary)


async def rule_exceptions(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None, rule_code: str, limit: int = 200
) -> list[S.RuleExceptionOut]:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return []
    result = await session.scalar(
        select(RuleResult).where(RuleResult.round_id == round_.id, RuleResult.rule_code == rule_code)
    )
    if result is None:
        return []
    rows = (
        await session.execute(
            select(RuleException).where(RuleException.rule_result_id == result.id).limit(limit)
        )
    ).scalars()
    return [S.RuleExceptionOut.model_validate(r, from_attributes=True) for r in rows]


# --------------------------------------------------- tab 3: reconciliation
_NOTICES = (
    "VAT appearing in the purchase register is not necessarily deductible input VAT. Import and "
    "reverse-charge VAT are added as reconciling items because neither appears on an invoice line.",
    "A transaction carrying no VAT cannot be classified as zero-rated, exempt, export or out of scope: "
    "the registers have no tax-treatment field. Treatment requires validation.",
    "Differences are not classified automatically. Anything not explained by a structural reconciling "
    "item remains unexplained until an auditor classifies it.",
)


async def reconciliation_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.ReconciliationView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.ReconciliationView(round_number=0, reconciliations=[], notices=list(_NOTICES))
    records = (
        (await session.execute(select(Reconciliation).where(Reconciliation.round_id == round_.id)))
        .scalars()
        .all()
    )
    return S.ReconciliationView(
        round_number=round_.round_number,
        reconciliations=[S.ReconciliationOut.model_validate(r, from_attributes=True) for r in records],
        notices=list(_NOTICES),
    )


# ------------------------------------------------------- tab 4: audit flags
async def _flag_rows(session: AsyncSession, round_: InvestigationRound) -> list[tuple[FlagState, AuditFlag]]:
    result = await session.execute(
        select(FlagState, AuditFlag)
        .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
        .where(FlagState.round_id == round_.id)
    )
    rows = result.all()
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    return sorted(
        rows, key=lambda pair: (order.get(pair[0].severity.value, 9), -(pair[0].vat_impact or Decimal(0)))
    )


def _to_row(state: FlagState, flag: AuditFlag) -> S.FlagRow:
    return S.FlagRow(
        flag_id=flag.id,
        state_id=state.id,
        flag_code=flag.flag_code,
        title=flag.title,
        severity=state.severity,
        status=state.status,
        transition=state.transition,
        evidence_status=state.evidence_status,
        records_affected=state.records_affected,
        amount_affected=state.amount_affected,
        vat_impact=state.vat_impact,
        explained_amount=state.explained_amount,
        first_raised_round=flag.first_raised_round,
        round_number=state.round_number,
        supporting_rules=len(state.rule_links),
    )


async def flags_view(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> S.FlagsView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.FlagsView(round_number=0, flags=[], counts={})
    rows = await _flag_rows(session, round_)
    flags = [_to_row(state, flag) for state, flag in rows]
    counts: dict[str, int] = {}
    for row in flags:
        counts[row.severity.value] = counts.get(row.severity.value, 0) + 1
        counts[row.status.value] = counts.get(row.status.value, 0) + 1
    counts["total"] = len(flags)
    return S.FlagsView(round_number=round_.round_number, flags=flags, counts=counts)


async def flag_detail(
    session: AsyncSession, case_id: uuid.UUID, flag_id: uuid.UUID, round_number: int | None
) -> S.FlagDetail | None:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return None
    state = await session.scalar(
        select(FlagState).where(FlagState.flag_id == flag_id, FlagState.round_id == round_.id)
    )
    flag = await session.get(AuditFlag, flag_id)
    if state is None or flag is None:
        return None

    supporting, exceptions = [], []
    for link in state.rule_links:
        result = await session.get(RuleResult, link.rule_result_id)
        if result is None:
            continue
        supporting.append(S.RuleResultOut.model_validate(result, from_attributes=True))
        rows = (
            await session.execute(
                select(RuleException).where(RuleException.rule_result_id == result.id).limit(60)
            )
        ).scalars()
        exceptions.extend(S.RuleExceptionOut.model_validate(r, from_attributes=True) for r in rows)

    reconciliation = None
    if flag.flag_code in ("SALES-RECON", "PURCHASE-RECON"):
        kinds = ("SALES", "OUTPUT_VAT") if flag.flag_code == "SALES-RECON" else ("PURCHASE", "INPUT_VAT")
        record = await session.scalar(
            select(Reconciliation).where(Reconciliation.round_id == round_.id, Reconciliation.kind.in_(kinds))
        )
        if record is not None:
            reconciliation = S.ReconciliationOut.model_validate(record, from_attributes=True)

    narratives = [
        S.NarrativeOut(
            kind=n.kind, content=n.content, model=n.model, target=n.target, prompt_version=n.prompt_version
        )
        for n in (
            await session.execute(select(FlagNarrative).where(FlagNarrative.flag_state_id == state.id))
        ).scalars()
    ]
    citations = [
        S.CitationOut.model_validate(c, from_attributes=True)
        for c in (
            await session.execute(
                select(RegulatoryCitation).where(RegulatoryCitation.flag_state_id == state.id)
            )
        ).scalars()
    ]

    decision = await session.scalar(
        select(FlagDecision)
        .where(FlagDecision.flag_id == flag_id)
        .order_by(FlagDecision.decided_at.desc())
        .limit(1)
    )
    return S.FlagDetail(
        row=_to_row(state, flag),
        observation=state.observation,
        why_flagged=state.why_flagged,
        recommended_step=state.recommended_step,
        evidence_available=list(state.evidence_available or []),
        evidence_missing=list(state.evidence_missing or []),
        supporting=supporting,
        exceptions=exceptions[:60],
        reconciliation=reconciliation,
        narratives=narratives,
        citations=citations,
        decision=_decision_dict(decision),
    )


def _decision_dict(decision: FlagDecision | None) -> dict | None:
    if decision is None:
        return None
    return {
        "decision": decision.decision.value,
        "rationale": decision.rationale,
        "decided_by": decision.decided_by,
        "decided_at": decision.decided_at.isoformat(),
        "round_number": decision.round_number,
    }


# --------------------------------------------------- tab 5: evidence requests
async def evidence_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.EvidenceView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.EvidenceView(round_number=0, recommendations=[], requests=[])

    records = (
        (
            await session.execute(
                select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == round_.id)
            )
        )
        .scalars()
        .all()
    )

    recommendations: list[S.RecommendationOut] = []
    for record in records:
        state = await session.get(FlagState, record.flag_state_id)
        flag = await session.get(AuditFlag, state.flag_id) if state else None
        recommendations.append(
            S.RecommendationOut(
                id=record.id,
                document_kind=record.document_kind,
                kind_label=DOCUMENT_KIND_LABELS.get(record.document_kind, record.document_kind.value),
                flag_code=flag.flag_code if flag else "",
                flag_title=flag.title if flag else "",
                proves=record.proves,
                rationale=record.rationale,
                population_count=record.population_count,
                population_value=record.population_value,
                sample_count=record.sample_count,
                sample_value=record.sample_value,
                sampling_method=record.sampling_method,
                sampling_criteria=list(record.sampling_criteria or []),
                priority=record.priority,
                status=record.status,
                origin=record.origin.value,
                auditor_comment=record.auditor_comment,
                samples=[S.SampleOut.model_validate(s, from_attributes=True) for s in record.samples],
            )
        )

    priority_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    recommendations.sort(key=lambda r: (priority_order.get(r.priority.value, 9), -(r.population_value or 0)))

    requests = []
    for request in (
        await session.execute(
            select(TaxpayerRequest)
            .where(TaxpayerRequest.case_id == case_id)
            .order_by(TaxpayerRequest.created_at)
        )
    ).scalars():
        items, flags = [], set()
        for item in request.items:
            received = (
                (
                    await session.execute(
                        select(CaseDocument.filename)
                        .join(EvidenceSubmission, EvidenceSubmission.document_id == CaseDocument.id)
                        .where(EvidenceSubmission.request_item_id == item.id)
                    )
                )
                .scalars()
                .all()
            )
            if item.flag_id:
                flag = await session.get(AuditFlag, item.flag_id)
                if flag:
                    flags.add(flag.title)
            items.append(
                S.RequestItemOut(
                    id=item.id,
                    document_kind=item.document_kind,
                    kind_label=DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value),
                    description=item.description,
                    status=item.status,
                    transaction_refs=list(item.transaction_refs or []),
                    received_documents=list(received),
                )
            )
        requests.append(
            S.TaxpayerRequestOut(
                id=request.id,
                request_number=request.request_number,
                status=request.status,
                created_at=request.created_at,
                sent_at=request.sent_at,
                items=items,
                related_flags=sorted(flags),
            )
        )

    return S.EvidenceView(
        round_number=round_.round_number, recommendations=recommendations, requests=requests
    )


# ------------------------------------------------------------ tabs 6, 7, 8
async def regulatory_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.RegulatoryView:
    from . import regulatory as reg

    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.RegulatoryView(
            round_number=0, corpus_loaded=reg.corpus_loaded(), corpus_name=reg.corpus_name(), entries=[]
        )

    entries: list[S.RegulatoryEntry] = []
    for state, flag in await _flag_rows(session, round_):
        citations = [
            S.CitationOut.model_validate(c, from_attributes=True)
            for c in (
                await session.execute(
                    select(RegulatoryCitation).where(RegulatoryCitation.flag_state_id == state.id)
                )
            ).scalars()
        ]
        narrative = await session.scalar(
            select(FlagNarrative).where(FlagNarrative.flag_state_id == state.id).limit(1)
        )
        applicability = citations[0].applicability if citations else "INSUFFICIENT_EVIDENCE"
        entries.append(
            S.RegulatoryEntry(
                flag_code=flag.flag_code,
                flag_title=flag.title,
                facts_established=list(state.evidence_available or []),
                potential_treatment=(
                    narrative.content[:400] if narrative else "No hypothesis recorded for this flag."
                ),
                conditions=list(state.evidence_missing or []),
                evidence_available=list(state.evidence_available or []),
                evidence_missing=list(state.evidence_missing or []),
                citations=citations,
                applicability=applicability,
            )
        )
    return S.RegulatoryView(
        round_number=round_.round_number,
        corpus_loaded=reg.corpus_loaded(),
        corpus_name=reg.corpus_name(),
        entries=entries,
    )


async def assessment_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.AssessmentView:
    round_ = await resolve_round(session, case_id, round_number)
    materiality = MaterialityPolicy()
    if round_ is None:
        return S.AssessmentView(
            round_number=0,
            materiality=materiality.describe(),
            issues=[],
            findings=[],
            confirmed_vat_impact=None,
        )

    issues: list[S.AssessmentIssue] = []
    for state, flag in await _flag_rows(session, round_):
        # Only what is material, or already carries a decision, reaches here.
        decision = await session.scalar(
            select(FlagDecision)
            .where(FlagDecision.flag_id == flag.id)
            .order_by(FlagDecision.decided_at.desc())
            .limit(1)
        )
        material = materiality.is_material(state.amount_affected) or materiality.is_material(state.vat_impact)
        if not material and decision is None:
            continue

        detail = await flag_detail(session, case_id, flag.id, round_.round_number)
        requested = (
            (
                await session.execute(
                    select(RequestItem.description)
                    .join(TaxpayerRequest)
                    .where(TaxpayerRequest.case_id == case_id, RequestItem.flag_id == flag.id)
                )
            )
            .scalars()
            .all()
        )
        received = (
            (
                await session.execute(
                    select(CaseDocument.filename)
                    .join(EvidenceSubmission, EvidenceSubmission.document_id == CaseDocument.id)
                    .join(RequestItem, RequestItem.id == EvidenceSubmission.request_item_id)
                    .where(RequestItem.flag_id == flag.id)
                )
            )
            .scalars()
            .all()
        )

        issues.append(
            S.AssessmentIssue(
                flag_id=flag.id,
                flag_code=flag.flag_code,
                title=flag.title,
                severity=state.severity,
                status=state.status,
                observation=state.observation,
                investigation_performed=list(state.evidence_available or []),
                reconciliation=detail.reconciliation if detail else None,
                evidence_requested=list(requested),
                evidence_received=list(received),
                remaining_difference=state.amount_affected,
                vat_impact=state.vat_impact,
                regulatory=detail.citations if detail else [],
                ai_assessment=detail.narratives[0].content if detail and detail.narratives else None,
                decision=_decision_dict(decision),
            )
        )

    findings = (await session.execute(select(Finding).where(Finding.case_id == case_id))).scalars().all()
    confirmed = quantise(sum((f.vat_impact or Decimal(0) for f in findings), start=Decimal(0)))
    return S.AssessmentView(
        round_number=round_.round_number,
        materiality=materiality.describe(),
        issues=issues,
        findings=[
            {
                "flag_id": str(f.flag_id),
                "statement": f.statement,
                "vat_impact": str(f.vat_impact or ""),
                "round_number": f.round_number,
            }
            for f in findings
        ],
        confirmed_vat_impact=confirmed if findings else None,
    )


async def timeline(session: AsyncSession, case_id: uuid.UUID) -> S.TimelineView:
    entries = (
        await session.execute(
            select(InvestigationEvent)
            .where(InvestigationEvent.case_id == case_id)
            .order_by(InvestigationEvent.occurred_at, InvestigationEvent.id)
        )
    ).scalars()
    return S.TimelineView(
        entries=[
            S.TimelineEntry(
                id=e.id,
                round_number=e.round_number,
                event_type=e.event_type.value,
                title=e.title,
                detail=e.detail,
                actor=e.actor,
                occurred_at=e.occurred_at,
            )
            for e in entries
        ]
    )


# ------------------------------------------------------------------ writes
async def record_event(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    event_type: EventType,
    title: str,
    detail: dict | None = None,
    round_number: int | None = None,
    actor: str = "Auditor",
) -> InvestigationEvent:
    """Appends one entry to the case timeline. The trail is never rewritten."""
    event = InvestigationEvent(
        case_id=case_id,
        round_number=round_number,
        event_type=event_type,
        title=title,
        detail=detail or {},
        actor=actor,
    )
    session.add(event)
    await session.flush()
    return event


async def update_recommendation(
    session: AsyncSession, recommendation_id: uuid.UUID, payload: S.RecommendationUpdate
) -> EvidenceRecommendation | None:
    """Applies the auditor's changes before the item is asked for.

    Anything the system proposed may be rewritten: what it asks for, the
    document kind, the scope, and the sampled transactions. A recommendation
    the auditor has altered is marked EDITED rather than APPROVED, so the
    request shows which items came from the system unchanged.
    """
    record = await session.get(EvidenceRecommendation, recommendation_id)
    if record is None:
        return None

    edited = False
    if payload.priority is not None:
        record.priority = payload.priority
    if payload.auditor_comment is not None:
        record.auditor_comment = payload.auditor_comment
    if payload.proves is not None and payload.proves != record.proves:
        record.proves = payload.proves
        edited = True
    if payload.document_kind is not None and payload.document_kind != record.document_kind:
        record.document_kind = payload.document_kind
        edited = True
    if payload.scope_note is not None and payload.scope_note != record.scope_note:
        record.scope_note = payload.scope_note
        edited = True
    if payload.sample_count is not None and payload.sample_count >= 0:
        # The auditor may widen the scope, up to the full population.
        capped = min(payload.sample_count, record.population_count)
        edited = edited or capped != record.sample_count
        record.sample_count = capped

    if payload.sample_references is not None:
        await _replace_samples(session, record, payload.sample_references)
        record.sample_count = len(payload.sample_references)
        record.sampling_method = "Auditor-selected transactions"
        edited = True

    if payload.status is not None:
        record.status = payload.status
    elif edited and record.status is RecommendationStatus.PROPOSED:
        record.status = RecommendationStatus.EDITED

    await session.flush()
    return record


async def _replace_samples(
    session: AsyncSession, record: EvidenceRecommendation, references: list[str]
) -> None:
    """Swaps the sampled transactions for the auditor's own selection."""
    await session.execute(
        delete(RecommendationSample).where(RecommendationSample.recommendation_id == record.id)
    )
    for index, reference in enumerate(references):
        session.add(
            RecommendationSample(
                recommendation_id=record.id,
                reference=reference,
                # An auditor-chosen reference carries no system-computed amount.
                amount=None,
                selection_reason="Selected by the auditor",
                rank=index,
            )
        )
    await session.flush()
    # The bulk delete bypasses the identity map, so the loaded collection would
    # otherwise still hold the rows that are now gone.
    session.expire(record, ["samples"])


async def create_recommendation(
    session: AsyncSession, case_id: uuid.UUID, payload: S.RecommendationCreate
) -> EvidenceRecommendation | None:
    """An item the auditor adds that the system did not propose."""
    round_ = await resolve_round(session, case_id, None)
    if round_ is None:
        return None

    flag_state_id = None
    if payload.flag_id is not None:
        flag_state_id = await session.scalar(
            select(FlagState.id)
            .where(FlagState.flag_id == payload.flag_id, FlagState.round_id == round_.id)
            .limit(1)
        )
    if flag_state_id is None:
        # Not every ask traces to a flag; some come from the auditor's judgement.
        flag_state_id = await session.scalar(
            select(FlagState.id).where(FlagState.round_id == round_.id).limit(1)
        )
    if flag_state_id is None:
        return None

    record = EvidenceRecommendation(
        round_id=round_.id,
        flag_state_id=flag_state_id,
        document_kind=payload.document_kind,
        proves=payload.proves,
        rationale="Added by the auditor.",
        population_count=len(payload.sample_references),
        population_value=None,
        sample_count=len(payload.sample_references),
        sample_value=None,
        sampling_method="Auditor-selected transactions" if payload.sample_references else "Auditor judgement",
        sampling_criteria=[],
        priority=payload.priority,
        status=RecommendationStatus.APPROVED,
        origin=RecommendationOrigin.AUDITOR,
        scope_note=payload.scope_note,
        auditor_comment=payload.auditor_comment,
    )
    session.add(record)
    await session.flush()
    if payload.sample_references:
        await _replace_samples(session, record, payload.sample_references)

    await record_event(
        session,
        case_id=case_id,
        round_number=round_.round_number,
        event_type=EventType.RECOMMENDATION_EDITED,
        title=f"Auditor added an evidence request: {payload.document_kind.value}",
        detail={"proves": payload.proves, "origin": "AUDITOR"},
    )
    return record


async def delete_recommendation(session: AsyncSession, recommendation_id: uuid.UUID) -> bool:
    """Removes an item from the ask.

    A system recommendation is rejected rather than deleted, so the round keeps
    the record of what was proposed; only an auditor's own item is removed.
    """
    record = await session.get(EvidenceRecommendation, recommendation_id)
    if record is None:
        return False
    if record.origin is RecommendationOrigin.AUDITOR:
        await session.delete(record)
    else:
        record.status = RecommendationStatus.REJECTED
    await session.flush()
    return True


async def create_request(
    session: AsyncSession, case_id: uuid.UUID, payload: S.CreateRequestBody
) -> TaxpayerRequest | None:
    approved = []
    for recommendation_id in payload.recommendation_ids:
        record = await session.get(EvidenceRecommendation, recommendation_id)
        if record is not None and record.status in (
            RecommendationStatus.APPROVED,
            RecommendationStatus.EDITED,
        ):
            approved.append(record)
    if not approved:
        return None

    existing = await session.scalar(
        select(func.count(TaxpayerRequest.id)).where(TaxpayerRequest.case_id == case_id)
    )
    request = TaxpayerRequest(
        case_id=case_id,
        request_number=f"REQ-{(existing or 0) + 1:03d}",
        status=RequestStatus.DRAFT,
        notes=payload.notes,
    )
    session.add(request)
    await session.flush()

    for record in approved:
        state = await session.get(FlagState, record.flag_state_id)
        samples = [s.reference for s in record.samples]
        session.add(
            RequestItem(
                request_id=request.id,
                recommendation_id=record.id,
                flag_id=state.flag_id if state else None,
                document_kind=record.document_kind,
                description=f"{DOCUMENT_KIND_LABELS.get(record.document_kind, record.document_kind.value)} — "
                f"{record.proves}",
                transaction_refs=samples,
                status=RequestItemStatus.OUTSTANDING,
            )
        )

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=None,
            event_type=EventType.REQUEST_CREATED,
            title=f"Taxpayer Request {request.request_number} created",
            detail={"items": len(approved)},
            actor="Auditor",
        )
    )
    await session.flush()
    return request


async def update_request_status(
    session: AsyncSession, request_id: uuid.UUID, status: RequestStatus
) -> TaxpayerRequest | None:
    request = await session.get(TaxpayerRequest, request_id)
    if request is None:
        return None
    request.status = status
    if status is RequestStatus.SENT and request.sent_at is None:
        request.sent_at = datetime.now(UTC)
        session.add(
            InvestigationEvent(
                case_id=request.case_id,
                event_type=EventType.REQUEST_SENT,
                title=f"Taxpayer Request {request.request_number} sent",
                detail={"items": len(request.items)},
                actor="Auditor",
            )
        )
    if status is RequestStatus.CLOSED:
        request.closed_at = datetime.now(UTC)
    await session.flush()
    return request


async def record_decision(
    session: AsyncSession, case_id: uuid.UUID, flag_id: uuid.UUID, payload: S.DecisionBody, round_number: int
) -> FlagDecision | None:
    flag = await session.get(AuditFlag, flag_id)
    if flag is None or flag.case_id != case_id:
        return None

    decision = FlagDecision(
        flag_id=flag_id,
        round_number=round_number,
        decision=payload.decision,
        rationale=payload.rationale,
        decided_by=payload.decided_by,
    )
    session.add(decision)
    await session.flush()

    # A finding exists only because an auditor confirmed one.
    if payload.decision is AuditorDecision.CONFIRM_FINDING:
        state = await session.scalar(
            select(FlagState)
            .where(FlagState.flag_id == flag_id)
            .order_by(FlagState.round_number.desc())
            .limit(1)
        )
        existing = await session.scalar(select(Finding).where(Finding.flag_id == flag_id))
        if existing is None:
            # Seeded from the flag so the auditor has somewhere to start. Every
            # field is theirs to rewrite afterwards, and once they do the
            # engine never writes over it.
            citations = (
                (
                    await session.execute(
                        select(RegulatoryCitation.article)
                        .where(RegulatoryCitation.flag_state_id == state.id)
                        .order_by(RegulatoryCitation.retrieval_score.desc())
                    )
                )
                .scalars()
                .all()
                if state is not None
                else []
            )
            evidence = (
                (
                    await session.execute(
                        select(CaseDocument.filename)
                        .join(EvidenceSubmission, EvidenceSubmission.document_id == CaseDocument.id)
                        .join(RequestItem, RequestItem.id == EvidenceSubmission.request_item_id)
                        .where(RequestItem.flag_id == flag_id)
                    )
                )
                .scalars()
                .all()
            )
            session.add(
                Finding(
                    case_id=case_id,
                    flag_id=flag_id,
                    decision_id=decision.id,
                    round_number=round_number,
                    title=flag.title,
                    statement=state.observation if state else flag.title,
                    rationale=payload.rationale,
                    amount=state.amount_affected if state else None,
                    vat_impact=state.vat_impact if state else None,
                    regulatory_reference="; ".join(dict.fromkeys(citations)),
                    supporting_evidence=sorted(set(evidence)),
                )
            )
        else:
            # Re-confirming points the finding at the current decision without
            # touching anything the auditor has written.
            existing.decision_id = decision.id
            existing.round_number = round_number

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=round_number,
            event_type=EventType.DECISION_RECORDED,
            title=f"{flag.title} — {payload.decision.value.replace('_', ' ').title()}",
            detail={"flag_code": flag.flag_code, "decision": payload.decision.value},
            actor=payload.decided_by,
        )
    )
    await session.flush()
    return decision


async def flag_status_counts(session: AsyncSession, case_id: uuid.UUID) -> dict[str, int]:
    round_ = await resolve_round(session, case_id, None)
    if round_ is None:
        return {}
    rows = await _flag_rows(session, round_)
    counts: dict[str, int] = {}
    for state, _ in rows:
        counts[state.status.value] = counts.get(state.status.value, 0) + 1
    counts["open"] = sum(
        v
        for k, v in counts.items()
        if k in (FlagStatus.OPEN.value, FlagStatus.EVIDENCE_REQUIRED.value, FlagStatus.UNDER_REVIEW.value)
    )
    return counts


async def enrich_round(
    session: AsyncSession, case_id: uuid.UUID, round_: InvestigationRound, llm, sink, case_number: str
) -> dict[str, int]:
    """Adds the AI and regulatory layers on top of a completed round.

    Both are strictly additive: the deterministic result is already stored and
    is never modified here. A failure in either layer leaves the round intact,
    because an audit must not depend on a model being reachable.
    """
    from ..ai import FlagHypothesisAgent
    from ..investigation.flags import DEFINITIONS_BY_CODE
    from . import regulatory as reg

    narratives = citations = 0
    agent = FlagHypothesisAgent(llm)

    for state, flag in await _flag_rows(session, round_):
        definition = DEFINITIONS_BY_CODE.get(flag.flag_code)

        try:
            # Aggregates only - no register rows are sent to the model.
            content = await agent.run(
                case_id=case_number,
                flag_title=flag.title,
                observation=state.observation,
                why_flagged=state.why_flagged,
                records_affected=state.records_affected,
                amount_affected=str(state.amount_affected or "not calculable"),
                supporting="\n".join(state.evidence_available or []),
            )
            spec = llm.model_for(agent.spec.role)
            session.add(
                FlagNarrative(
                    flag_state_id=state.id,
                    kind="HYPOTHESIS",
                    content=content,
                    model_role=agent.spec.role.value,
                    target=llm.target_name,
                    adapter=llm.adapter_name,
                    model=spec.model,
                    prompt_version=agent.spec.prompt.version,
                    trace_id=sink.last_trace_id if sink else None,
                )
            )
            narratives += 1
        except Exception:  # noqa: BLE001 - the round stands without a hypothesis
            pass

        if definition and definition.regulatory_tags:
            try:
                for passage in await reg.retrieve_for_tags(llm, definition.regulatory_tags):
                    session.add(
                        RegulatoryCitation(
                            flag_state_id=state.id,
                            source_document=passage["source_document"],
                            article=passage["article"],
                            extract=passage["extract"],
                            relevance=f"Retrieved for: {', '.join(definition.regulatory_tags)}",
                            applicability=passage["applicability"],
                            retrieval_score=Decimal(str(round(passage["score"], 4))),
                            corpus_name=reg.corpus_name() or "",
                        )
                    )
                    citations += 1
            except Exception:  # noqa: BLE001 - never fall back to model memory
                pass

    await session.flush()
    return {"narratives": narratives, "citations": citations}


# ------------------------------------------------- taxpayer correspondence
CORRESPONDENCE_LABELS = {
    CorrespondenceType.INFORMATION_REQUEST: "Information / document request",
    CorrespondenceType.FOLLOW_UP_REQUEST: "Follow-up information request",
    CorrespondenceType.FINDINGS_COMMUNICATION: "Findings communication",
}


async def _case_header(session: AsyncSession, case_id: uuid.UUID) -> corr.CaseHeader | None:
    case = await session.get(AuditCase, case_id)
    if case is None:
        return None
    taxpayer = await session.get(Taxpayer, case.taxpayer_id)
    return corr.CaseHeader(
        case_number=case.case_number,
        taxpayer_name=taxpayer.name if taxpayer else "Taxpayer",
        tax_period_from=case.tax_period_from,
        tax_period_to=case.tax_period_to,
        manager=case.audit_manager or "",
        officer=case.audit_officer or "",
        supervisor=case.audit_supervisor or "",
    )


async def _correspondence_out(session: AsyncSession, record: Correspondence) -> S.CorrespondenceOut:
    request_number, related = "", []
    if record.request_id is not None:
        request = await session.get(TaxpayerRequest, record.request_id)
        if request is not None:
            request_number = request.request_number
            related = sorted(
                {
                    code
                    for code in (
                        await session.execute(
                            select(AuditFlag.flag_code)
                            .join(RequestItem, RequestItem.flag_id == AuditFlag.id)
                            .where(RequestItem.request_id == request.id)
                        )
                    ).scalars()
                    if code
                }
            )
    return S.CorrespondenceOut(
        id=record.id,
        kind=record.kind,
        kind_label=CORRESPONDENCE_LABELS[record.kind],
        status=record.status,
        version=record.version,
        round_number=record.round_number,
        subject=record.subject,
        body=record.body,
        generated_body=record.generated_body,
        due_at=record.due_at,
        auditor_edited=record.auditor_edited,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        request_id=record.request_id,
        request_number=request_number,
        outcome_id=record.outcome_id,
        provenance=record.provenance or {},
        related_flags=related,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def correspondence_view(session: AsyncSession, case_id: uuid.UUID) -> S.CorrespondenceView:
    """The full correspondence history for the case, newest first."""
    records = (
        await session.execute(
            select(Correspondence)
            .where(Correspondence.case_id == case_id)
            .order_by(Correspondence.created_at.desc())
        )
    ).scalars()
    return S.CorrespondenceView(items=[await _correspondence_out(session, r) for r in records])


async def draft_request_letter(
    session: AsyncSession, case_id: uuid.UUID, payload: S.DraftRequestBody
) -> Correspondence | None:
    """Composes a request letter from one taxpayer request's approved items.

    A second draft for the same request supersedes the first rather than
    editing it, so what was previously drafted stays on the record.
    """
    request = await session.get(TaxpayerRequest, payload.request_id)
    if request is None or request.case_id != case_id:
        return None
    header = await _case_header(session, case_id)
    if header is None:
        return None

    items = (
        (
            await session.execute(
                select(RequestItem).where(RequestItem.request_id == request.id).order_by(RequestItem.id)
            )
        )
        .scalars()
        .all()
    )
    if not items:
        return None

    lines = []
    for item in items:
        scope = ""
        if item.recommendation_id is not None:
            recommendation = await session.get(EvidenceRecommendation, item.recommendation_id)
            if recommendation is not None:
                scope = recommendation.scope_note
        lines.append(
            corr.RequestLine(
                document_kind=item.document_kind,
                kind_label=DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value),
                description=item.description,
                period_from=item.period_from,
                period_to=item.period_to,
                transaction_refs=list(item.transaction_refs or []),
                scope_note=scope,
            )
        )

    # An earlier round having produced a letter makes this one a follow-up.
    prior = await session.scalar(
        select(func.count(Correspondence.id)).where(
            Correspondence.case_id == case_id,
            Correspondence.kind.in_(
                (CorrespondenceType.INFORMATION_REQUEST, CorrespondenceType.FOLLOW_UP_REQUEST)
            ),
        )
    )
    kind = CorrespondenceType.FOLLOW_UP_REQUEST if prior else CorrespondenceType.INFORMATION_REQUEST

    round_ = await resolve_round(session, case_id, None)
    draft = corr.compose_information_request(
        header,
        lines,
        kind=kind,
        due_at=payload.due_at or request.due_at,
        request_number=request.request_number,
        round_number=round_.round_number if round_ else None,
        auditor_note=payload.auditor_note,
    )

    return await _store_draft(
        session,
        case_id=case_id,
        kind=kind,
        draft=draft,
        round_number=round_.round_number if round_ else None,
        request_id=request.id,
        due_at=payload.due_at or request.due_at,
        supersede_filter=Correspondence.request_id == request.id,
    )


async def draft_findings_letter(
    session: AsyncSession,
    case_id: uuid.UUID,
    payload: S.DraftFindingsBody,
    findings: list[S.FindingOut],
    outcome_id: uuid.UUID | None,
    outcome_version: int | None,
) -> Correspondence | None:
    """Composes the findings letter from confirmed findings only."""
    header = await _case_header(session, case_id)
    if header is None:
        return None

    chosen = findings
    if payload.finding_ids:
        wanted = set(payload.finding_ids)
        chosen = [f for f in findings if f.id in wanted]

    draft = corr.compose_findings_communication(
        header,
        [
            corr.FindingLine(
                title=f.title,
                statement=f.statement,
                amount=f.amount,
                vat_impact=f.vat_impact,
                regulatory_reference=f.regulatory_reference,
            )
            for f in chosen
        ],
        outcome_version=outcome_version,
        due_at=payload.due_at,
        auditor_note=payload.auditor_note,
    )

    return await _store_draft(
        session,
        case_id=case_id,
        kind=CorrespondenceType.FINDINGS_COMMUNICATION,
        draft=draft,
        round_number=None,
        outcome_id=outcome_id,
        due_at=payload.due_at,
        supersede_filter=Correspondence.kind == CorrespondenceType.FINDINGS_COMMUNICATION,
    )


async def _store_draft(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    kind: CorrespondenceType,
    draft: corr.Draft,
    round_number: int | None,
    supersede_filter,
    request_id: uuid.UUID | None = None,
    outcome_id: uuid.UUID | None = None,
    due_at=None,
) -> Correspondence:
    """Writes a new version, marking any earlier unapproved draft superseded."""
    previous = (
        (
            await session.execute(
                select(Correspondence).where(
                    Correspondence.case_id == case_id,
                    Correspondence.status != CorrespondenceStatus.SUPERSEDED,
                    supersede_filter,
                )
            )
        )
        .scalars()
        .all()
    )
    version = 1
    for record in previous:
        version = max(version, record.version + 1)
        record.status = CorrespondenceStatus.SUPERSEDED

    # A composed draft that trips the internal-vocabulary guard is a bug in the
    # composer, so the check is recorded rather than silently passed over.
    leaks = corr.internal_leaks(draft.body)
    provenance = dict(draft.provenance)
    provenance["internal_terms_check"] = "clean" if not leaks else f"flagged: {', '.join(leaks)}"

    record = Correspondence(
        case_id=case_id,
        request_id=request_id,
        outcome_id=outcome_id,
        kind=kind,
        status=CorrespondenceStatus.DRAFT,
        round_number=round_number,
        version=version,
        subject=draft.subject,
        body=draft.body,
        generated_body=draft.body,
        due_at=due_at,
        provenance=provenance,
    )
    session.add(record)
    await session.flush()

    await record_event(
        session,
        case_id=case_id,
        round_number=round_number,
        event_type=EventType.CORRESPONDENCE_DRAFTED,
        title=f"{CORRESPONDENCE_LABELS[kind]} drafted (version {version})",
        detail={"subject": draft.subject, "kind": kind.value, **provenance},
    )
    return record


async def update_correspondence(
    session: AsyncSession, correspondence_id: uuid.UUID, payload: S.CorrespondenceUpdate
) -> Correspondence | None:
    """Saves the auditor's edits. The generated draft is kept for comparison."""
    record = await session.get(Correspondence, correspondence_id)
    if record is None:
        return None

    edited = False
    if payload.subject is not None and payload.subject != record.subject:
        record.subject = payload.subject
        edited = True
    if payload.body is not None and payload.body != record.body:
        record.body = payload.body
        edited = True
    if payload.due_at is not None:
        record.due_at = payload.due_at
    if edited:
        record.auditor_edited = True
    record.updated_at = datetime.now(UTC)

    approving = payload.status is CorrespondenceStatus.APPROVED
    if payload.status is not None:
        record.status = payload.status
    if approving:
        record.approved_by = payload.approved_by or "Auditor"
        record.approved_at = datetime.now(UTC)

    await session.flush()
    await record_event(
        session,
        case_id=record.case_id,
        round_number=record.round_number,
        event_type=(EventType.CORRESPONDENCE_APPROVED if approving else EventType.CORRESPONDENCE_UPDATED),
        title=(
            f"{CORRESPONDENCE_LABELS[record.kind]} approved"
            if approving
            else f"{CORRESPONDENCE_LABELS[record.kind]} edited"
        ),
        detail={"version": record.version, "auditor_edited": record.auditor_edited},
        actor=record.approved_by or "Auditor",
    )
    return record


# ------------------------------------------------------------ findings
async def update_finding(
    session: AsyncSession, finding_id: uuid.UUID, payload: S.FindingUpdate
) -> Finding | None:
    """The auditor's wording and figures win over anything the system seeded."""
    record = await session.get(Finding, finding_id)
    if record is None:
        return None

    for field in ("title", "statement", "rationale", "regulatory_reference", "auditor_comment"):
        value = getattr(payload, field)
        if value is not None:
            setattr(record, field, value)
    if payload.supporting_evidence is not None:
        record.supporting_evidence = list(payload.supporting_evidence)
        # A JSON column assigned a list SQLAlchemy considers equal to the one it
        # holds would not be written; saying so explicitly removes the doubt.
        flag_modified(record, "supporting_evidence")
    if payload.amount is not None:
        record.amount = payload.amount
    if payload.vat_impact is not None:
        record.vat_impact = payload.vat_impact
    # Clearing is explicit: an omitted field means "leave it", not "erase it".
    if payload.clear_amount:
        record.amount = None
    if payload.clear_vat_impact:
        record.vat_impact = None

    record.auditor_edited = True
    record.updated_at = datetime.now(UTC)
    await session.flush()

    await record_event(
        session,
        case_id=record.case_id,
        round_number=record.round_number,
        event_type=EventType.FINDING_EDITED,
        title=f"Finding edited: {record.title or record.statement[:60]}",
        detail={"finding_id": str(record.id)},
    )
    return record


async def outcome_version_for(session: AsyncSession, outcome_id: uuid.UUID) -> int:
    """The version of the outcome a report was built from."""
    record = await session.get(InvestigationOutcome, outcome_id)
    return record.version if record else 0


async def report_extras(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """Case facts the report template asks for that live outside the outcome."""
    letters = (
        (
            await session.execute(
                select(Correspondence)
                .where(
                    Correspondence.case_id == case_id,
                    Correspondence.status == CorrespondenceStatus.APPROVED,
                )
                .order_by(Correspondence.created_at)
            )
        )
        .scalars()
        .all()
    )
    correspondence = [
        f"{CORRESPONDENCE_LABELS[letter.kind]} - {letter.subject} "
        f"({letter.approved_at.date().isoformat() if letter.approved_at else 'draft'})"
        for letter in letters
    ]

    # What the engine actually ran, named by rule category rather than by code.
    round_ = await resolve_round(session, case_id, None)
    procedures: list[str] = []
    if round_ is not None:
        rows = (
            await session.execute(
                select(RuleResult.category, func.count(RuleResult.id))
                .where(RuleResult.round_id == round_.id, RuleResult.status != RuleStatus.NOT_RUN)
                .group_by(RuleResult.category)
            )
        ).all()
        for category, count in sorted(rows, key=lambda r: r[0].value):
            label = category.value.replace("_", " ").lower()
            procedures.append(f"{count} {label} check(s) performed.")
    # What was asked for and what came back, for the template's documentation row.
    documents: list[str] = []
    requests = (
        (
            await session.execute(
                select(TaxpayerRequest)
                .where(TaxpayerRequest.case_id == case_id)
                .order_by(TaxpayerRequest.created_at)
            )
        )
        .scalars()
        .all()
    )
    for request in requests:
        items = (
            (await session.execute(select(RequestItem).where(RequestItem.request_id == request.id)))
            .scalars()
            .all()
        )
        for item in items:
            label = DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)
            documents.append(f"{label} - requested {request.request_number}, {item.status.value.lower()}")

    attached = (
        (
            await session.execute(
                select(CaseDocument.filename)
                .where(CaseDocument.case_id == case_id, CaseDocument.superseded_by.is_(None))
                .order_by(CaseDocument.uploaded_at)
            )
        )
        .scalars()
        .all()
    )
    documents.extend(f"{name} - obtained" for name in attached)

    return {
        "correspondence": correspondence,
        "procedures": procedures,
        "documents": documents,
    }
