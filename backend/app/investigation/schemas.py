"""API shapes for the investigation workspace."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from ..domain.documents import DocumentKind, ValidationStatus
from .enums import (
    Applicability,
    AuditorDecision,
    EvidenceStatus,
    ExplanationCategory,
    FlagStatus,
    LifecycleTransition,
    ParseStatus,
    Priority,
    RecommendationStatus,
    ReconciliationKind,
    RequestItemStatus,
    RequestStatus,
    RoundStatus,
    RuleCategory,
    RuleStatus,
    Severity,
)


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------ tab 1: data
class PackSlot(Model):
    """One of the three initial-pack slots."""

    document_kind: DocumentKind
    label: str
    status: ValidationStatus
    document_id: uuid.UUID | None = None
    dataset_id: uuid.UUID | None = None
    filename: str | None = None
    uploaded_at: datetime | None = None
    period_from: date | None = None
    period_to: date | None = None
    parse_status: ParseStatus | None = None
    parse_error: str | None = None
    #: Registers only.
    invoice_count: int | None = None
    total_amount: Decimal | None = None
    total_vat: Decimal | None = None
    missing_fields: list[str] = []
    skipped_rows: int = 0
    mapping_confidence: list[dict] = []


class EvidenceDocument(Model):
    id: uuid.UUID
    document_kind: DocumentKind
    kind_label: str
    filename: str
    uploaded_at: datetime
    validation_status: ValidationStatus
    sufficiency: str | None = None
    request_number: str | None = None
    related_flags: list[str] = []
    row_count: int | None = None


class RoundSummary(Model):
    id: uuid.UUID
    round_number: int
    trigger: str
    status: RoundStatus
    started_at: datetime
    finished_at: datetime | None
    summary: dict


class InvestigationSummary(Model):
    pack: list[PackSlot]
    additional_evidence: list[EvidenceDocument]
    rounds: list[RoundSummary]
    latest_round: int | None
    #: Which analyses would run right now, and which would be skipped.
    readiness: dict


# ------------------------------------------- tab 2: validation & calculations
class RuleResultOut(Model):
    rule_code: str
    rule_name: str
    category: RuleCategory
    status: RuleStatus
    severity: Severity
    records_evaluated: int
    records_affected: int
    amount_affected: Decimal | None
    vat_impact: Decimal | None
    metrics: dict
    skipped_reason: str | None
    summary: str


class RuleExceptionOut(Model):
    reference: str
    computed: dict
    amount: Decimal | None
    vat_impact: Decimal | None


class ValidationSection(Model):
    key: str
    label: str
    available: bool
    records_analysed: int
    passed: int
    warnings: int
    exceptions: int
    not_run: int
    results: list[RuleResultOut]


class ValidationView(Model):
    round_number: int
    sections: list[ValidationSection]
    totals: dict


# --------------------------------------------------- tab 3: reconciliation
class ReconciliationItemOut(Model):
    category: ExplanationCategory
    label: str
    amount: Decimal
    classified_by: str
    source: str


class ReconciliationOut(Model):
    kind: ReconciliationKind
    label: str
    declared: Decimal | None
    reconstructed: Decimal | None
    explained: Decimal
    unexplained: Decimal | None
    declared_source: str
    reconstructed_source: str
    items: list[ReconciliationItemOut]


class ReconciliationView(Model):
    round_number: int
    reconciliations: list[ReconciliationOut]
    #: Standing caveats the auditor must see beside the numbers.
    notices: list[str]


# ------------------------------------------------------- tab 4: audit flags
class FlagRow(Model):
    flag_id: uuid.UUID
    state_id: uuid.UUID
    flag_code: str
    title: str
    severity: Severity
    status: FlagStatus
    transition: LifecycleTransition
    evidence_status: EvidenceStatus
    records_affected: int
    amount_affected: Decimal | None
    vat_impact: Decimal | None
    explained_amount: Decimal | None
    first_raised_round: int
    round_number: int
    supporting_rules: int


class NarrativeOut(Model):
    kind: str
    content: str
    model: str
    target: str
    prompt_version: str


class CitationOut(Model):
    source_document: str
    article: str
    extract: str
    relevance: str
    applicability: Applicability
    corpus_name: str


class FlagDetail(Model):
    row: FlagRow
    observation: str
    why_flagged: str
    recommended_step: str
    evidence_available: list[str]
    evidence_missing: list[str]
    supporting: list[RuleResultOut]
    exceptions: list[RuleExceptionOut]
    reconciliation: ReconciliationOut | None
    narratives: list[NarrativeOut]
    citations: list[CitationOut]
    decision: dict | None


class FlagsView(Model):
    round_number: int
    flags: list[FlagRow]
    counts: dict


# --------------------------------------------------- tab 5: evidence requests
class SampleOut(Model):
    reference: str
    amount: Decimal | None
    vat_amount: Decimal | None
    selection_reason: str
    rank: int


class RecommendationOut(Model):
    id: uuid.UUID
    document_kind: DocumentKind
    kind_label: str
    flag_code: str
    flag_title: str
    proves: str
    rationale: str
    population_count: int
    population_value: Decimal | None
    sample_count: int
    sample_value: Decimal | None
    sampling_method: str
    sampling_criteria: list[str]
    priority: Priority
    status: RecommendationStatus
    origin: str
    auditor_comment: str
    samples: list[SampleOut]


class RequestItemOut(Model):
    id: uuid.UUID
    document_kind: DocumentKind
    kind_label: str
    description: str
    status: RequestItemStatus
    transaction_refs: list[str]
    received_documents: list[str] = []


class TaxpayerRequestOut(Model):
    id: uuid.UUID
    request_number: str
    status: RequestStatus
    created_at: datetime
    sent_at: datetime | None
    items: list[RequestItemOut]
    related_flags: list[str]


class EvidenceView(Model):
    round_number: int
    recommendations: list[RecommendationOut]
    requests: list[TaxpayerRequestOut]


# ------------------------------------------------------------ tabs 6, 7, 8
class RegulatoryEntry(Model):
    flag_code: str
    flag_title: str
    facts_established: list[str]
    potential_treatment: str
    conditions: list[str]
    evidence_available: list[str]
    evidence_missing: list[str]
    citations: list[CitationOut]
    applicability: Applicability


class RegulatoryView(Model):
    round_number: int
    corpus_loaded: bool
    corpus_name: str | None
    entries: list[RegulatoryEntry]


class AssessmentIssue(Model):
    flag_id: uuid.UUID
    flag_code: str
    title: str
    severity: Severity
    status: FlagStatus
    observation: str
    investigation_performed: list[str]
    reconciliation: ReconciliationOut | None
    evidence_requested: list[str]
    evidence_received: list[str]
    remaining_difference: Decimal | None
    vat_impact: Decimal | None
    regulatory: list[CitationOut]
    ai_assessment: str | None
    decision: dict | None


class AssessmentView(Model):
    round_number: int
    materiality: dict
    issues: list[AssessmentIssue]
    findings: list[dict]
    confirmed_vat_impact: Decimal | None


class TimelineEntry(Model):
    id: uuid.UUID
    round_number: int | None
    event_type: str
    title: str
    detail: dict
    actor: str
    occurred_at: datetime


class TimelineView(Model):
    entries: list[TimelineEntry]


# --------------------------------------------------------------- requests in
class RunRoundRequest(BaseModel):
    trigger: str = "INITIAL"


class RecommendationUpdate(BaseModel):
    status: RecommendationStatus | None = None
    priority: Priority | None = None
    sample_count: int | None = None
    auditor_comment: str | None = None


class CreateRequestBody(BaseModel):
    recommendation_ids: list[uuid.UUID]
    notes: str = ""


class RequestStatusUpdate(BaseModel):
    status: RequestStatus


class DecisionBody(BaseModel):
    decision: AuditorDecision
    rationale: str
    decided_by: str = "Auditor"
