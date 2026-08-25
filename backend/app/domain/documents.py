"""Document taxonomy.

The initial investigation pack is three typed slots. Everything else is
additional evidence, requested during the investigation and kept separate from
the pack. The evidence recommendation layer may only ever propose a kind from
this list - a model cannot invent a document type.
"""

from enum import StrEnum


class DocumentKind(StrEnum):
    # --- initial investigation pack -------------------------------------
    VAT_RETURN = "VAT_RETURN"
    SALES_REGISTER = "SALES_REGISTER"
    PURCHASE_REGISTER = "PURCHASE_REGISTER"

    # --- additional evidence --------------------------------------------
    SALES_INVOICE = "SALES_INVOICE"
    PURCHASE_INVOICE = "PURCHASE_INVOICE"
    CREDIT_NOTE = "CREDIT_NOTE"
    DEBIT_NOTE = "DEBIT_NOTE"
    BANK_STATEMENT = "BANK_STATEMENT"
    TRIAL_BALANCE = "TRIAL_BALANCE"
    GENERAL_LEDGER = "GENERAL_LEDGER"
    POS_REPORT = "POS_REPORT"
    CUSTOMS_IMPORT = "CUSTOMS_IMPORT"
    EXPORT_DOCUMENTATION = "EXPORT_DOCUMENTATION"
    CONTRACT = "CONTRACT"
    PAYMENT_EVIDENCE = "PAYMENT_EVIDENCE"
    ADJUSTMENT_SCHEDULE = "ADJUSTMENT_SCHEDULE"
    PREVIOUS_VAT_RETURN = "PREVIOUS_VAT_RETURN"
    SUPPORTING_SCHEDULE = "SUPPORTING_SCHEDULE"
    OTHER = "OTHER"


DOCUMENT_KIND_LABELS: dict[DocumentKind, str] = {
    DocumentKind.VAT_RETURN: "VAT Return",
    DocumentKind.SALES_REGISTER: "Sales Register",
    DocumentKind.PURCHASE_REGISTER: "Purchase Register",
    DocumentKind.SALES_INVOICE: "Sales invoices",
    DocumentKind.PURCHASE_INVOICE: "Purchase invoices",
    DocumentKind.CREDIT_NOTE: "Credit notes",
    DocumentKind.DEBIT_NOTE: "Debit notes",
    DocumentKind.BANK_STATEMENT: "Bank statement",
    DocumentKind.TRIAL_BALANCE: "Trial balance",
    DocumentKind.GENERAL_LEDGER: "General ledger",
    DocumentKind.POS_REPORT: "POS report",
    DocumentKind.CUSTOMS_IMPORT: "Customs / import records",
    DocumentKind.EXPORT_DOCUMENTATION: "Export documentation",
    DocumentKind.CONTRACT: "Contracts",
    DocumentKind.PAYMENT_EVIDENCE: "Payment evidence",
    DocumentKind.ADJUSTMENT_SCHEDULE: "Adjustment schedule",
    DocumentKind.PREVIOUS_VAT_RETURN: "Previous VAT returns",
    DocumentKind.SUPPORTING_SCHEDULE: "Supporting schedules",
    DocumentKind.OTHER: "Other evidence",
}

#: The three slots that make up the initial pack, in display order.
INITIAL_PACK: tuple[DocumentKind, ...] = (
    DocumentKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER,
)


class DocumentPack(StrEnum):
    INITIAL = "INITIAL"
    ADDITIONAL = "ADDITIONAL"


class ValidationStatus(StrEnum):
    """Lifecycle of one uploaded document."""

    NOT_UPLOADED = "NOT_UPLOADED"
    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    VALIDATED = "VALIDATED"
    ERROR = "ERROR"


class EvidenceSufficiency(StrEnum):
    """Receiving a document is not the same as it answering the question."""

    PENDING_REVIEW = "PENDING_REVIEW"
    SUFFICIENT = "SUFFICIENT"
    INSUFFICIENT = "INSUFFICIENT"


def pack_for(kind: DocumentKind) -> DocumentPack:
    return DocumentPack.INITIAL if kind in INITIAL_PACK else DocumentPack.ADDITIONAL
