"""Document taxonomy.

The initial investigation pack takes whatever the auditor has: any number of
workbooks, of any kind on this list. Three of those kinds carry the core VAT
arithmetic - the return and the two registers - so the readiness message and the
reconciliation rules name them specifically, but nothing stops the pack holding
a general ledger, twelve monthly registers, or a bank statement besides.

Evidence received in answer to a request during the investigation stays separate
from the pack, so what the audit started from is never confused with what the
taxpayer produced under challenge. The evidence recommendation layer may only
ever propose a kind from this list - a model cannot invent a document type.
"""

from enum import StrEnum


class DocumentKind(StrEnum):
    # --- the core VAT arithmetic ----------------------------------------
    VAT_RETURN = "VAT_RETURN"
    SALES_REGISTER = "SALES_REGISTER"
    PURCHASE_REGISTER = "PURCHASE_REGISTER"

    # --- everything else an auditor may attach or request ----------------
    SALES_INVOICE = "SALES_INVOICE"
    PURCHASE_INVOICE = "PURCHASE_INVOICE"
    CREDIT_NOTE = "CREDIT_NOTE"
    DEBIT_NOTE = "DEBIT_NOTE"
    BANK_STATEMENT = "BANK_STATEMENT"
    TRIAL_BALANCE = "TRIAL_BALANCE"
    GENERAL_LEDGER = "GENERAL_LEDGER"
    POS_REPORT = "POS_REPORT"
    CUSTOMS_IMPORT = "CUSTOMS_IMPORT"
    #: The other direction of the same customs system: goods that left. What a
    #: zero-rated sale is evidenced by, and a different document from the
    #: export documentation below - that is a certificate for one supply, this
    #: is the register of every declaration in the period.
    CUSTOMS_EXPORT = "CUSTOMS_EXPORT"
    #: The taxpayer's own listing of what it imported, and of what it exported.
    #: Not the customs registers above and not a substitute for them: those are
    #: the declarations the customs system holds, and these are what the
    #: taxpayer's books say about the same movements. Keeping them apart is the
    #: whole point - a listing that agrees with the declarations is evidence,
    #: and one that does not is the finding.
    TAXPAYER_IMPORTS = "TAXPAYER_IMPORTS"
    TAXPAYER_EXPORTS = "TAXPAYER_EXPORTS"
    #: The taxpayer's listing of the purchases it treated as exempt. Purchase
    #: shaped and filed apart from the purchase register on purpose: the
    #: register is the population every input-tax test is drawn from, and lines
    #: carrying no recoverable tax do not belong in it. Separating them is also
    #: the only way the exempt box on the return has anything to be put
    #: against - folded into the register they would be a share of a total
    #: nobody can single out again.
    EXEMPT_PURCHASES = "EXEMPT_PURCHASES"
    #: The taxpayer's listing of the purchases they accounted for themselves.
    #: The sibling of the one above and separate from it for the same reason,
    #: with one difference that decides every comparison drawn from it: the
    #: exempt box states no tax and this one states a great deal. The supplier
    #: charges none - that is what the reverse charge means - so the tax is on
    #: the return and on no line of any document the taxpayer could send.
    REVERSE_CHARGE_PURCHASES = "REVERSE_CHARGE_PURCHASES"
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
    DocumentKind.TRIAL_BALANCE: "Trial Balance",
    DocumentKind.GENERAL_LEDGER: "General ledger",
    DocumentKind.POS_REPORT: "POS report",
    DocumentKind.CUSTOMS_IMPORT: "Import Declarations",
    DocumentKind.CUSTOMS_EXPORT: "Export Declarations",
    DocumentKind.TAXPAYER_IMPORTS: "Imports (from taxpayer)",
    DocumentKind.TAXPAYER_EXPORTS: "Exports (from taxpayer)",
    DocumentKind.EXEMPT_PURCHASES: "Exempt Purchases",
    DocumentKind.REVERSE_CHARGE_PURCHASES: "Reverse-Charge Purchases",
    DocumentKind.EXPORT_DOCUMENTATION: "Export documentation",
    DocumentKind.CONTRACT: "Contracts",
    DocumentKind.PAYMENT_EVIDENCE: "Payment evidence",
    DocumentKind.ADJUSTMENT_SCHEDULE: "Adjustment schedule",
    DocumentKind.PREVIOUS_VAT_RETURN: "Previous VAT returns",
    DocumentKind.SUPPORTING_SCHEDULE: "Supporting schedules",
    DocumentKind.OTHER: "Other evidence",
}

#: The three the VAT arithmetic is built on. Always shown, even when absent,
#: because their absence is what the readiness message has to explain.
CORE_PACK: tuple[DocumentKind, ...] = (
    DocumentKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER,
)

#: Kinds that always have a place on the pack, whether or not one is attached.
#:
#: The three core documents, both directions of the customs register, the trial
#: balance and the bank statement. None of the latter four is part of the core
#: VAT arithmetic - a return reconciles against the two registers with or
#: without them - so they are not in :data:`CORE_PACK` and the readiness message
#: does not count them against it. But all are read as data, checked by their
#: own rules, and asked for often enough that a slot which only appears once
#: something has been dropped on it is a slot an auditor does not know exists.
#: Anything else appears once a sheet is assigned to it.
#:
#: The bank statement makes that argument better than anything already here:
#: twelve rules require one - the deposit reconciliations, the VAT control
#: account checks and a cut-off test - and every one of them reported NOT_RUN on
#: every case, because the only way to reach the slot was to already know it
#: existed.
PINNED_SLOTS: tuple[DocumentKind, ...] = (
    *CORE_PACK,
    DocumentKind.CUSTOMS_IMPORT,
    DocumentKind.CUSTOMS_EXPORT,
    DocumentKind.TAXPAYER_IMPORTS,
    DocumentKind.TAXPAYER_EXPORTS,
    DocumentKind.EXEMPT_PURCHASES,
    DocumentKind.REVERSE_CHARGE_PURCHASES,
    DocumentKind.TRIAL_BALANCE,
    DocumentKind.BANK_STATEMENT,
)

#: Kinds an auditor can attach to the pack, in display order. Everything the
#: taxonomy knows, so nothing an auditor holds is turned away.
ATTACHABLE_KINDS: tuple[DocumentKind, ...] = (
    *CORE_PACK,
    DocumentKind.CUSTOMS_IMPORT,
    DocumentKind.CUSTOMS_EXPORT,
    DocumentKind.TAXPAYER_IMPORTS,
    DocumentKind.TAXPAYER_EXPORTS,
    DocumentKind.EXEMPT_PURCHASES,
    DocumentKind.REVERSE_CHARGE_PURCHASES,
    DocumentKind.TRIAL_BALANCE,
    DocumentKind.GENERAL_LEDGER,
    DocumentKind.BANK_STATEMENT,
    DocumentKind.POS_REPORT,
    DocumentKind.SALES_INVOICE,
    DocumentKind.PURCHASE_INVOICE,
    DocumentKind.CREDIT_NOTE,
    DocumentKind.DEBIT_NOTE,
    DocumentKind.EXPORT_DOCUMENTATION,
    DocumentKind.PAYMENT_EVIDENCE,
    DocumentKind.ADJUSTMENT_SCHEDULE,
    DocumentKind.PREVIOUS_VAT_RETURN,
    DocumentKind.SUPPORTING_SCHEDULE,
    DocumentKind.CONTRACT,
    DocumentKind.OTHER,
)


class DocumentPack(StrEnum):
    INITIAL = "INITIAL"
    ADDITIONAL = "ADDITIONAL"
    #: Arrived from the taxpayer against no request item. Kept rather than
    #: filed with the opening pack, because a document sent in answer to
    #: something is evidence about the answer even when it answers nothing
    #: that was asked - and burying it in the initial pack loses that.
    UNSOLICITED = "UNSOLICITED"
    #: Went the other way: a blank template or covering schedule the auditor
    #: sent *to* the taxpayer with a request. It is part of the case record -
    #: what was asked for, in the form it was asked in - and it is emphatically
    #: not evidence. An empty template read as a register would classify as one,
    #: contribute nothing to it, and put a population of zero rows behind checks
    #: that would then report a clean file. So these are stored and never
    #: parsed, never classified, and never counted as anything the taxpayer sent.
    OUTBOUND = "OUTBOUND"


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
    """Where a document belongs when nothing else says.

    Answering a request makes a document evidence whatever its kind; attaching
    it to the pack makes it pack whatever its kind. This is only the fallback
    for the kinds that have an obvious home.
    """
    return DocumentPack.INITIAL if kind in CORE_PACK else DocumentPack.ADDITIONAL
