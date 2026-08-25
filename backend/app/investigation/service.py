"""Read and write operations behind the investigation workspace."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import (
    DOCUMENT_KIND_LABELS,
    INITIAL_PACK,
    DocumentKind,
    DocumentPack,
    ValidationStatus,
)
from ..domain.money import MaterialityPolicy, quantise
from ..models import CaseDocument
from . import schemas as S
from .enums import (
    AuditorDecision,
    DatasetKind,
    EventType,
    FlagStatus,
    RecommendationStatus,
    RequestItemStatus,
    RequestStatus,
    RuleCategory,
    RuleStatus,
)
from .models import (
    AuditFlag,
    Dataset,
    EvidenceRecommendation,
    EvidenceSubmission,
    Finding,
    FlagDecision,
    FlagNarrative,
    FlagState,
    InvestigationEvent,
    InvestigationRound,
    Reconciliation,
    RegulatoryCitation,
    RequestItem,
    RuleException,
    RuleResult,
    TaxpayerRequest,
)

#: Which dataset each pack slot expects.
_SLOT_DATASETS = {
    DocumentKind.VAT_RETURN: DatasetKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
}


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
    slots: list[S.PackSlot] = []
    available: list[str] = []

    for kind in INITIAL_PACK:
        document = await session.scalar(
            select(CaseDocument)
            .where(
                CaseDocument.case_id == case_id,
                CaseDocument.document_kind == kind,
                CaseDocument.superseded_by.is_(None),
            )
            .order_by(CaseDocument.uploaded_at.desc())
            .limit(1)
        )
        dataset = await _current_dataset(session, case_id, _SLOT_DATASETS[kind])
        if document is None:
            slots.append(
                S.PackSlot(
                    document_kind=kind, label=DOCUMENT_KIND_LABELS[kind], status=ValidationStatus.NOT_UPLOADED
                )
            )
            continue

        available.append(kind.value)
        mappings = [
            {"field": m.field, "source_header": m.source_header, "confidence": float(m.confidence)}
            for m in (dataset.mappings if dataset else [])
        ]
        slots.append(
            S.PackSlot(
                document_kind=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                status=document.validation_status,
                document_id=document.id,
                dataset_id=dataset.id if dataset else None,
                filename=document.filename,
                uploaded_at=document.uploaded_at,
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
        additional_evidence=evidence,
        rounds=rounds,
        latest_round=rounds[-1].round_number if rounds else None,
        readiness=_readiness(available, bool(evidence)),
    )


def _readiness(available: list[str], has_evidence: bool) -> dict:
    """States plainly which analyses will run and which will be skipped."""
    has_return = DocumentKind.VAT_RETURN.value in available
    has_sales = DocumentKind.SALES_REGISTER.value in available
    has_purchases = DocumentKind.PURCHASE_REGISTER.value in available

    will_run, will_skip = [], []
    (will_run if has_return else will_skip).append("VAT return validation")
    (will_run if has_sales else will_skip).append("Sales register validation")
    (will_run if has_purchases else will_skip).append("Purchase register validation")
    (will_run if has_return and has_sales else will_skip).append("Sales reconciliation")
    (will_run if has_return and has_purchases else will_skip).append("Purchase reconciliation")
    if has_evidence:
        will_run.append("Evidence-enabled analysis")
    else:
        will_skip.append("Evidence-enabled analysis")

    return {
        "can_run": bool(available),
        "present": available,
        "will_run": will_run,
        "will_skip": will_skip,
        "message": f"{len(available)} of 3 initial documents present."
        if len(available) < 3
        else "Full initial pack present.",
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
async def update_recommendation(
    session: AsyncSession, recommendation_id: uuid.UUID, payload: S.RecommendationUpdate
) -> EvidenceRecommendation | None:
    record = await session.get(EvidenceRecommendation, recommendation_id)
    if record is None:
        return None
    if payload.status is not None:
        record.status = payload.status
    if payload.priority is not None:
        record.priority = payload.priority
    if payload.auditor_comment is not None:
        record.auditor_comment = payload.auditor_comment
    if payload.sample_count is not None and payload.sample_count >= 0:
        # The auditor may widen the scope, up to the full population.
        record.sample_count = min(payload.sample_count, record.population_count)
    await session.flush()
    return record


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
            session.add(
                Finding(
                    case_id=case_id,
                    flag_id=flag_id,
                    decision_id=decision.id,
                    round_number=round_number,
                    statement=payload.rationale,
                    vat_impact=state.vat_impact if state else None,
                )
            )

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
