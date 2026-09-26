"""Pydantic request/response models.

Field validation delegates to :mod:`app.domain.ksa` so the API and the database
constraints enforce exactly the same ZATCA rules.
"""

import uuid
from datetime import UTC, date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .domain import ksa
from .domain.documents import DocumentKind
from .domain.gastat import unknown_codes
from .domain.status import AssessmentKind, CaseStatus, PlaceOfAudit, TaxpayerSize, TaxType
from .investigation.schemas import ResponseClockOut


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
    #: Optional: a registration may be raised before the sector is known, and
    #: an audit is not blocked on a classification the auditor may not yet hold.
    #: Codes given are still checked against the catalogue below.
    activity_codes: list[str] = Field(default_factory=list)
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
    #: The day the case was opened. Today where it is not given.
    #:
    #: A real one is not always registered the day it was opened - a case
    #: raised on Sunday and entered on Tuesday is two days old, not none - and
    #: every clock on the case counts from here: how long it has been open, and
    #: what the caseload screen sorts by.
    #:
    #: Never in the future. A case opened tomorrow is a negative number of days
    #: old, and the age calculation floors at zero, so it would read as opened
    #: today and say nothing about being wrong.
    created_on: date | None = None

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
        if self.created_on is not None and self.created_on > datetime.now(UTC).date():
            raise ValueError("A case cannot be opened on a date that has not arrived yet.")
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
    #:
    #: A different clock from :attr:`response` below, and both are shown. This
    #: one counts how long since anybody touched the case; that one counts how
    #: long the taxpayer has had. A case can be quiet because the audit is
    #: waiting on a register that is not overdue yet, and quiet because nobody
    #: has looked at it since July, and one number cannot say which.
    days_since_status_update: int
    #: Where the taxpayer stands on the request that is furthest down the
    #: escalation, or ``None`` on a case where nothing has been asked for yet.
    #:
    #: Null is a state and must render as one - a dash, never a reassuring
    #: badge. A case where no letter ever went out is not on time; there is
    #: nothing for it to be on time for.
    response: ResponseClockOut | None = None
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


class CaseRemovalOut(BaseModel):
    """What deleting one audit case would take with it.

    Read before the delete, so the confirmation can name the case's own numbers
    rather than warn in the abstract.
    """

    model_config = ConfigDict(from_attributes=True)

    case_number: str
    taxpayer: str
    documents: int
    rounds: int
    issues: int
    findings: int
    letters_sent: int
    untouched: bool


class SheetPreview(BaseModel):
    """One sheet of an uploaded workbook, as the parser sees it.

    Cells are strings because this is for looking at, not for computing on:
    the figures the platform acts on are the parsed boxes, and rendering a
    second, separately-formatted copy of them invites the two to disagree.
    """

    sheet_name: str
    rows: list[list[str]]
    #: Set when the sheet was longer than the preview limit.
    truncated: bool = False
    total_rows: int = 0


class DocumentPreview(BaseModel):
    """A document opened for reading, with how the parser read it.

    ``column_roles`` is the part worth showing: a return read from the wrong
    column is the one failure that produces confident, wrong figures, and the
    only way an auditor can catch it is to see which column was taken for what.
    """

    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    document_kind: DocumentKind
    sheet_names: list[str]
    sheet: SheetPreview
    #: Column index per role - label, number, amount, adjustment, vat - for a
    #: VAT return. Empty for documents whose columns carry no fixed meaning.
    column_roles: dict[str, int] = Field(default_factory=dict)
    #: Boxes recognised on this sheet, for a VAT return.
    recognised_boxes: int = 0
    unmatched_rows: list[str] = Field(default_factory=list)
    #: The header the sheet itself gives each located column, keyed by column
    #: index. Shown in preference to the platform's own name for the field, so
    #: what the viewer calls a column is what the file calls it.
    column_labels: dict[str, str] = Field(default_factory=dict)
    #: Registers only: invoice lines read, and the columns that were not.
    #: A column nobody mapped is carried past the engine in silence otherwise,
    #: and the auditor should be told which of theirs those are.
    parsed_rows: int = 0
    unread_columns: list[str] = Field(default_factory=list)


class CaseDraftOut(BaseModel):
    """A suggested case for the auditor to review, edit and then save.

    ``drafted`` is false when no model produced one - offline, or unreachable -
    and ``reason`` then says why in words the form can show unchanged. The
    fields stay empty in that case rather than carrying a fabricated taxpayer.
    """

    drafted: bool
    reason: str | None = None
    name: str = ""
    address: str = ""
    activity_codes: list[str] = Field(default_factory=list)
    size: str = ""
    tin: str = ""
    vat_number: str = ""
    phone: str = ""
    email: str = ""
    creation_reason: str = ""
    audited_before: bool = False
    previous_findings: str = ""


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
class SwitchedOffOut(BaseModel):
    """Why a check is not running, who decided, and when."""

    reason: str
    by: str
    at: date
    says: str


class ValidationRuleOut(BaseModel):
    """One check, as the platform declares it."""

    code: str
    #: Empty where the rule's code is its name, which is how the rulebook
    #: identifies its own rules.
    name: str
    #: VALIDATION, COMPLETENESS, RECONCILIATION or INVESTIGATION.
    family: str
    what_is_checked: str
    #: Empty for a check that states no formula. Rendered as an absence rather
    #: than filled in, because a threshold nobody wrote is an invented rule.
    expected_condition: str
    tolerance: str
    #: Empty where the check declares none - a reconciliation bridge and a probe
    #: both decline to grade their own result in advance.
    severity: str
    category: str
    #: "rulebook" for a rule the ZATCA spec states, "platform" for a check this
    #: platform adds on top of it, "reconciliation" for a bridge,
    #: "investigation" for a probe or flag, "module" for a check a module
    #: performs and declares.
    source: str
    #: ARITHMETIC, MATCHING or REASONING.
    execution: str
    also_requires: list[str]
    #: True where the rule waits for those documents, false where it merely also
    #: applies to them and runs over whichever are present.
    requires_all: bool
    #: Documents whose arrival would settle an exception. Taken from what the
    #: check declares; empty where it declares none.
    settled_by: list[str] = []
    #: Retrieval tags, never citations.
    regulatory_tags: list[str] = []
    #: Reconciliation only: whether the bridge runs today, in part, or waits.
    availability: str = ""
    #: Prose the check declares that has no column of its own, as label and text.
    detail: list[tuple[str, str]] = []
    active: bool = True
    switchable: bool = False
    switched_off: SwitchedOffOut | None = None


class ValidationRuleGroupOut(BaseModel):
    """Every check in one family that reads one document type."""

    document_kind: str
    label: str
    rules: list[ValidationRuleOut]


class RuleFamilyOut(BaseModel):
    """One of the four kinds of question the platform asks."""

    family: str
    label: str
    #: What the reader should know before reading the rows beneath.
    note: str
    total: int
    groups: list[ValidationRuleGroupOut]


class ValidationRuleCatalogueOut(BaseModel):
    """The whole catalogue.

    ``groups`` is the validation family alone, kept because it is the question
    the page was built to answer; ``families`` is all four.
    """

    groups: list[ValidationRuleGroupOut]
    families: list[RuleFamilyOut] = []
