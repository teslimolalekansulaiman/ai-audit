"""Pydantic request/response models.

Field validation delegates to :mod:`app.domain.ksa` so the API and the database
constraints enforce exactly the same ZATCA rules.
"""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .domain import ksa
from .domain.gastat import unknown_codes
from .domain.status import AssessmentKind, CaseStatus, PlaceOfAudit, TaxpayerSize, TaxType


# --------------------------------------------------------------- reference data
class SectionOut(BaseModel):
    code: str
    label: str


class ActivityOut(BaseModel):
    code: str
    label: str
    section: str
    section_label: str


class ActivityCatalogueOut(BaseModel):
    """The GASTAT catalogue the frontend renders in its activity picker."""

    sections: list[SectionOut]
    activities: list[ActivityOut]


class TaxpayerSizeOut(BaseModel):
    value: TaxpayerSize
    label: str


class StatusOut(BaseModel):
    value: CaseStatus
    label: str
    #: 1-based position in the audit workflow.
    step: int


class AuditorOut(BaseModel):
    """One member of audit staff, with the caseload they are allowed."""

    name: str
    title: str
    #: "SMALL_MEDIUM", "LARGE", or empty for staff who oversee both segments.
    caseload: str = ""
    caseload_label: str = ""


class TeamRosterOut(BaseModel):
    managers: list[AuditorOut]
    supervisors: list[AuditorOut]
    officers: list[AuditorOut]


class AuditTeam(BaseModel):
    manager: str = Field(min_length=1, max_length=120)
    supervisor: str = Field(min_length=1, max_length=120)
    officer: str = Field(min_length=1, max_length=120)


# -------------------------------------------------------------------- taxpayer
class TaxpayerIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    contact_phone: str
    contact_address: str = Field(min_length=1)
    activity_codes: list[str] = Field(min_length=1)
    tin: str
    vat_number: str
    email: EmailStr
    size: TaxpayerSize

    @field_validator("tin")
    @classmethod
    def _check_tin(cls, value: str) -> str:
        return ksa.validate_tin(value)

    @field_validator("contact_phone")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        return ksa.validate_ksa_phone(value)

    @field_validator("activity_codes")
    @classmethod
    def _check_activities(cls, value: list[str]) -> list[str]:
        # Preserve entry order while dropping duplicates.
        deduped = list(dict.fromkeys(code.strip() for code in value))
        missing = unknown_codes(deduped)
        if missing:
            raise ValueError(f"Unknown GASTAT activity code(s): {', '.join(missing)}.")
        return deduped

    @model_validator(mode="after")
    def _check_vat_matches_tin(self) -> "TaxpayerIn":
        # Runs after the TIN validator so the cross-field rule sees clean values.
        self.vat_number = ksa.validate_vat_number(self.vat_number, self.tin)
        return self


class TaxpayerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    contact_phone: str
    contact_address: str
    activity_codes: list[str]
    tin: str
    vat_number: str
    email: str
    size: TaxpayerSize
    size_label: str


# ------------------------------------------------------------------ audit case
class AuditCaseCreate(BaseModel):
    #: Omit to have the server allocate the next number for the current year.
    case_number: str | None = None
    taxpayer: TaxpayerIn
    audited_before: bool
    previous_findings: str = ""
    creation_reason: str = Field(min_length=1)
    tax_period_from: date
    tax_period_to: date
    team: AuditTeam

    @field_validator("case_number")
    @classmethod
    def _check_case_number(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        candidate = value.strip().upper()
        if not candidate.startswith("VAT-"):
            raise ValueError("Audit case ID must use the format VAT-YYYY-NNNNN.")
        from .domain.case_number import is_valid_case_number

        if not is_valid_case_number(candidate):
            raise ValueError("Audit case ID must use the format VAT-YYYY-NNNNN, e.g. VAT-2026-00011.")
        return candidate

    @model_validator(mode="after")
    def _check_case(self) -> "AuditCaseCreate":
        if self.tax_period_to < self.tax_period_from:
            raise ValueError("Tax period end must fall on or after the start date.")
        if self.audited_before and not self.previous_findings.strip():
            raise ValueError("Record what the previous audit found.")
        if not self.audited_before:
            # The DB rejects findings without a prior audit; normalise rather than fail.
            self.previous_findings = ""
        return self


class CaseStatusUpdate(BaseModel):
    status: CaseStatus
    note: str = ""


class StatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: CaseStatus | None
    to_status: CaseStatus
    changed_at: datetime
    note: str


class AuditCaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    case_number: str
    taxpayer: TaxpayerOut
    status: CaseStatus
    status_label: str
    created_at: datetime
    last_status_update_at: datetime
    #: Whole days elapsed since the last status change, computed server-side.
    days_since_status_update: int
    audited_before: bool
    previous_findings: str
    creation_reason: str
    tax_period_from: date
    tax_period_to: date
    tax_type: TaxType
    place_of_audit: PlaceOfAudit
    team: AuditTeam


class CaseNumberOut(BaseModel):
    case_number: str


class ErrorOut(BaseModel):
    detail: str


# ------------------------------------------------------------------ documents
class CaseDocumentOut(BaseModel):
    """Attachment metadata. File bytes are served by the download endpoint."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    sheet_names: list[str]
    total_rows: int
    uploaded_at: datetime


class DocumentRejection(BaseModel):
    filename: str
    reason: str


class DocumentUploadResult(BaseModel):
    """Per-file outcome, so one bad workbook does not discard a whole batch."""

    accepted: list[CaseDocumentOut]
    rejected: list[DocumentRejection]


# ---------------------------------------------------------------- assessments
class AssessmentRequest(BaseModel):
    kind: AssessmentKind
    #: Required for DOCUMENT_ANALYSIS; ignored otherwise.
    document_text: str = ""


class CaseAssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: AssessmentKind
    kind_label: str
    content: str
    created_at: datetime
    #: Provenance recorded when the assessment was produced.
    model_role: str
    target: str
    adapter: str
    model: str
    prompt_version: str
    trace_id: uuid.UUID | None


class LLMTraceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    target: str
    adapter: str
    model: str
    model_version: str | None
    occurred_at: datetime
    latency_ms: int
    agent: str | None
    prompt_version: str | None
    retrieval_sources: list[str]
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    fallback_used: bool
    error: str | None


# ------------------------------------------------- the validation rule catalogue
class ValidationRuleOut(BaseModel):
    """One deterministic check, as the platform declares it."""

    code: str
    #: Empty where the rule's code is its name, which is how the rulebook
    #: identifies its own rules.
    name: str
    what_is_checked: str
    #: Empty for a check that states no formula. Rendered as an absence rather
    #: than filled in, because a threshold nobody wrote is an invented rule.
    expected_condition: str
    tolerance: str
    severity: str
    category: str
    #: "rulebook" for a rule the ZATCA spec states, "platform" for a check this
    #: platform adds on top of it.
    source: str
    also_requires: list[str]
    #: True where the rule waits for those documents, false where it merely also
    #: applies to them and runs over whichever are present.
    requires_all: bool


class ValidationRuleGroupOut(BaseModel):
    """Every check that reads one document type."""

    document_kind: str
    label: str
    rules: list[ValidationRuleOut]


class ValidationRuleCatalogueOut(BaseModel):
    groups: list[ValidationRuleGroupOut]
