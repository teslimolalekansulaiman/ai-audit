"""Audit case workflow statuses and the other fixed enumerations."""

from enum import StrEnum


class CaseStatus(StrEnum):
    """Lifecycle of an audit case, in workflow order."""

    CASE_OPENED = "CASE_OPENED"
    INITIAL_ASSESSMENT = "INITIAL_ASSESSMENT"
    AUDITOR_REQUESTED_DOCUMENTS = "AUDITOR_REQUESTED_DOCUMENTS"
    DOCUMENTS_RECEIVED_ANALYSIS = "DOCUMENTS_RECEIVED_ANALYSIS"
    TECHNICAL_ASSESSMENT = "TECHNICAL_ASSESSMENT"
    AUDIT_REPORT_CREATION = "AUDIT_REPORT_CREATION"
    #: The end of the ladder, and the only thing it was missing.
    #:
    #: Without it every audit ever completed sits at "Audit Report Creation"
    #: for the rest of time, so a finished case and one still being drafted
    #: are the same row in the caseload and nobody can count either. Nothing
    #: reaches it on its own: the investigation drives the six stages above,
    #: and closing a case is a decision somebody makes.
    CASE_CLOSED = "CASE_CLOSED"


#: Display labels served to clients so wording lives in one place.
STATUS_LABELS: dict[CaseStatus, str] = {
    CaseStatus.CASE_OPENED: "Case Opened",
    CaseStatus.INITIAL_ASSESSMENT: "Initial Assessment",
    CaseStatus.AUDITOR_REQUESTED_DOCUMENTS: "Auditor Requested Documents",
    CaseStatus.DOCUMENTS_RECEIVED_ANALYSIS: "Documents Received - Analysis",
    CaseStatus.TECHNICAL_ASSESSMENT: "Technical Assessment",
    CaseStatus.AUDIT_REPORT_CREATION: "Audit Report Creation",
    CaseStatus.CASE_CLOSED: "Closed",
}

#: Workflow order; index + 1 is the stage number shown in the UI.
STATUS_ORDER: tuple[CaseStatus, ...] = tuple(STATUS_LABELS)


class TaxType(StrEnum):
    """Only VAT is in scope for this platform."""

    VAT = "VAT"


class PlaceOfAudit(StrEnum):
    """Every case is a desk audit; field audits are out of scope."""

    DESK_AUDIT = "DESK_AUDIT"


PLACE_OF_AUDIT_LABELS: dict[PlaceOfAudit, str] = {PlaceOfAudit.DESK_AUDIT: "Desk Audit"}


class TaxpayerSize(StrEnum):
    """Enterprise size classification recorded against the taxpayer."""

    SMALL = "SMALL"
    MEDIUM = "MEDIUM"
    LARGE = "LARGE"


TAXPAYER_SIZE_LABELS: dict[TaxpayerSize, str] = {
    TaxpayerSize.SMALL: "Small",
    TaxpayerSize.MEDIUM: "Medium",
    TaxpayerSize.LARGE: "Large",
}


class AssessmentKind(StrEnum):
    """What an AI-produced assessment covers."""

    DOCUMENT_ANALYSIS = "DOCUMENT_ANALYSIS"
    INVESTIGATION = "INVESTIGATION"
    REPORT_DRAFT = "REPORT_DRAFT"


ASSESSMENT_KIND_LABELS: dict[AssessmentKind, str] = {
    AssessmentKind.DOCUMENT_ANALYSIS: "Document Analysis",
    AssessmentKind.INVESTIGATION: "Investigation",
    AssessmentKind.REPORT_DRAFT: "Report Draft",
}
