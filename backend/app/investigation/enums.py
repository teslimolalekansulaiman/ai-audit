"""Enumerations for the investigation domain.

The three-way separation the whole platform rests on lives here: a rule
produces a :class:`RuleStatus`, a consolidated issue carries a
:class:`FlagStatus`, and only an :class:`AuditorDecision` of
``CONFIRM_FINDING`` creates a finding.
"""

from enum import StrEnum


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


SEVERITY_ORDER: tuple[Severity, ...] = (
    Severity.CRITICAL,
    Severity.HIGH,
    Severity.MEDIUM,
    Severity.LOW,
    Severity.INFO,
)


class RuleStatus(StrEnum):
    PASSED = "PASSED"
    WARNING = "WARNING"
    EXCEPTION = "EXCEPTION"
    #: Required input was absent. Never a pass, never a failure.
    NOT_RUN = "NOT_RUN"


class RuleCategory(StrEnum):
    VAT_RETURN = "VAT_RETURN"
    SALES = "SALES"
    PURCHASE = "PURCHASE"
    RECONCILIATION = "RECONCILIATION"
    ANALYTICAL = "ANALYTICAL"
    EVIDENCE = "EVIDENCE"


class DatasetKind(StrEnum):
    """What a parsed dataset represents. Drives which rules can run."""

    VAT_RETURN = "VAT_RETURN"
    SALES_REGISTER = "SALES_REGISTER"
    PURCHASE_REGISTER = "PURCHASE_REGISTER"
    TRIAL_BALANCE = "TRIAL_BALANCE"
    GENERAL_LEDGER = "GENERAL_LEDGER"
    BANK_STATEMENT = "BANK_STATEMENT"
    POS_REPORT = "POS_REPORT"
    CUSTOMS_IMPORT = "CUSTOMS_IMPORT"
    SALES_INVOICE = "SALES_INVOICE"
    PURCHASE_INVOICE = "PURCHASE_INVOICE"


class ParseStatus(StrEnum):
    PARSED = "PARSED"
    NEEDS_MAPPING = "NEEDS_MAPPING"
    FAILED = "FAILED"


class RoundStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    #: Kept and visible, but marked as run against an input later withdrawn.
    SUPERSEDED = "SUPERSEDED"


class RoundTrigger(StrEnum):
    INITIAL = "INITIAL"
    ENHANCED = "ENHANCED"
    RERUN = "RERUN"


class FlagStatus(StrEnum):
    OPEN = "OPEN"
    EVIDENCE_REQUIRED = "EVIDENCE_REQUIRED"
    UNDER_REVIEW = "UNDER_REVIEW"
    POTENTIAL_FINDING = "POTENTIAL_FINDING"
    RESOLVED = "RESOLVED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


OPEN_FLAG_STATUSES: tuple[FlagStatus, ...] = (
    FlagStatus.OPEN,
    FlagStatus.EVIDENCE_REQUIRED,
    FlagStatus.UNDER_REVIEW,
    FlagStatus.POTENTIAL_FINDING,
)


class LifecycleTransition(StrEnum):
    """How a flag moved between one round and the next."""

    NEW = "NEW"
    UNCHANGED = "UNCHANGED"
    RESOLVED = "RESOLVED"
    PARTIALLY_RESOLVED = "PARTIALLY_RESOLVED"
    EVIDENCE_INSUFFICIENT = "EVIDENCE_INSUFFICIENT"
    POTENTIAL_FINDING = "POTENTIAL_FINDING"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class EvidenceStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    ADDITIONAL_REQUIRED = "ADDITIONAL_REQUIRED"
    REQUESTED = "REQUESTED"
    RECEIVED = "RECEIVED"
    INSUFFICIENT = "INSUFFICIENT"


class Priority(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RecommendationStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    EDITED = "EDITED"
    REJECTED = "REJECTED"


class RecommendationOrigin(StrEnum):
    SYSTEM = "SYSTEM"
    AUDITOR = "AUDITOR"


class RequestStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    SENT = "SENT"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CLOSED = "CLOSED"


class RequestItemStatus(StrEnum):
    OUTSTANDING = "OUTSTANDING"
    RECEIVED = "RECEIVED"
    INSUFFICIENT = "INSUFFICIENT"
    WITHDRAWN = "WITHDRAWN"


class AuditorDecision(StrEnum):
    """The only route to a finding."""

    CONFIRM_FINDING = "CONFIRM_FINDING"
    ACCEPT_EXPLANATION = "ACCEPT_EXPLANATION"
    REQUEST_MORE_EVIDENCE = "REQUEST_MORE_EVIDENCE"
    KEEP_UNDER_REVIEW = "KEEP_UNDER_REVIEW"
    CLOSE_WITHOUT_FINDING = "CLOSE_WITHOUT_FINDING"


class ReconciliationKind(StrEnum):
    SALES = "SALES"
    PURCHASE = "PURCHASE"
    OUTPUT_VAT = "OUTPUT_VAT"
    INPUT_VAT = "INPUT_VAT"


class ExplanationCategory(StrEnum):
    """Why part of a difference is explained. Never assigned automatically."""

    TIMING = "TIMING"
    ADJUSTMENT = "ADJUSTMENT"
    CREDIT_NOTE = "CREDIT_NOTE"
    CLASSIFICATION = "CLASSIFICATION"
    MISSING_TRANSACTION = "MISSING_TRANSACTION"
    DATA_QUALITY = "DATA_QUALITY"
    REVERSE_CHARGE = "REVERSE_CHARGE"
    UNRESOLVED = "UNRESOLVED"


class ClassifiedBy(StrEnum):
    SYSTEM_PROPOSED = "SYSTEM_PROPOSED"
    AUDITOR_CONFIRMED = "AUDITOR_CONFIRMED"


class Applicability(StrEnum):
    POTENTIALLY_APPLICABLE = "POTENTIALLY_APPLICABLE"
    SUPPORTED = "SUPPORTED"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class EventType(StrEnum):
    DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED"
    ROUND_STARTED = "ROUND_STARTED"
    ROUND_COMPLETED = "ROUND_COMPLETED"
    FLAG_RAISED = "FLAG_RAISED"
    FLAG_UPDATED = "FLAG_UPDATED"
    EVIDENCE_RECOMMENDED = "EVIDENCE_RECOMMENDED"
    REQUEST_CREATED = "REQUEST_CREATED"
    REQUEST_SENT = "REQUEST_SENT"
    EVIDENCE_RECEIVED = "EVIDENCE_RECEIVED"
    DECISION_RECORDED = "DECISION_RECORDED"
