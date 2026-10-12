"""What each comparison and each side of the reconciliation screen is called.

Kept apart from the service that serves the screen because the names are read
elsewhere too: an investigator's sentence citing ``recon:BOOKS_INPUT_VAT@r1`` is
shown with the comparison named as the reconciliation screen names it, and a
second copy of these names would drift from the first.
"""

from __future__ import annotations

from .enums import ReconciliationKind, ReconciliationSide

#: Named for what the comparison puts side by side, in plain words.
#:
#: They used to be named as the return names them - "output tax", "input tax",
#: "the consideration" - on the reasoning that an auditor should meet the same
#: words here as on the form in front of them. An auditor reading the screen
#: said the opposite: the labels obscured which of the two rows was the money
#: and which was the tax on it, which is the only thing the pair is there to
#: separate. The return's own wording has not been lost; it is on the source
#: line under each figure, where it says which box the number came from.
SIDE_LABELS: dict[ReconciliationSide, str] = {
    ReconciliationSide.OVERVIEW: "Net tax position",
    ReconciliationSide.SALES: "Sales: the total, and the VAT on it",
    ReconciliationSide.PURCHASES: "Purchases: the total, and the VAT on them",
    ReconciliationSide.BORDER: "Goods across the border",
    ReconciliationSide.BOOKS: "The books against the declaration",
    ReconciliationSide.CASH: "The money as the bank recorded it",
}

#: What each bridge is called, in the words the return and the law use.
BRIDGE_LABELS: dict[ReconciliationKind, str] = {
    ReconciliationKind.NET_VAT: "Net tax due or reclaimable",
    ReconciliationKind.SALES: "Total sales, excluding VAT",
    ReconciliationKind.OUTPUT_VAT: "VAT charged on sales",
    ReconciliationKind.PURCHASE: "Total purchases, excluding VAT",
    ReconciliationKind.INPUT_VAT: "VAT paid on purchases",
    ReconciliationKind.IMPORT_VAT_VS_RETURN: "Import VAT at the border",
    ReconciliationKind.IMPORTS_VALUE_VS_RETURN: "Imports declared at the border",
    ReconciliationKind.IMPORTS_PAID_VS_RETURN: "Imports with VAT paid at customs",
    ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN: "Imports with VAT deferred to the return",
    ReconciliationKind.IMPORTS_VS_PURCHASES: "Import declarations against the purchase records",
    ReconciliationKind.EXPORTS_VS_RETURN: "Exports against the return's export box",
    ReconciliationKind.EXPORTS_VS_SALES: "Exports against the sales register",
    ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS: (
        "The taxpayer's export listing against the declarations customs cleared"
    ),
    ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES: (
        "The taxpayer's export listing against their sales register"
    ),
    ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS: (
        "The taxpayer's import listing against the declarations customs cleared"
    ),
    ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES: (
        "The taxpayer's import listing against their purchase register"
    ),
    # The books comparisons are named "what against what", in the terms an
    # auditor reconciling a trial balance uses, so the title alone says which
    # two figures were put side by side.
    ReconciliationKind.BOOKS_REVENUE: "TB Revenue vs. Sales Register",
    ReconciliationKind.BOOKS_REVENUE_VS_RETURN: (
        "Revenue, Customer Advances & Other Income vs. VAT Return Sales"
    ),
    ReconciliationKind.BOOKS_OUTPUT_VAT: "TB Output VAT vs. VAT Return Output VAT",
    ReconciliationKind.BOOKS_INPUT_VAT: "TB Input VAT vs. VAT Return Input VAT",
    ReconciliationKind.BOOKS_NET_VAT: "TB Net VAT Position vs. VAT Return",
    # Fixed asset accounts only: capital work in progress is not read by this
    # comparison, so the title does not say it is.
    ReconciliationKind.BOOKS_FIXED_ASSETS: "Customs Imports vs. Fixed Asset Additions",
    ReconciliationKind.BOOKS_INVENTORY: "Purchases vs. Inventory / Cost of Sales",
    ReconciliationKind.BOOKS_INVENTORY_VS_SALES: "Inventory Credit Movement vs. Declared Sales",
    ReconciliationKind.BOOKS_RECEIVABLES: "Customer Debit Movement vs. VAT-Inclusive Sales",
    ReconciliationKind.BOOKS_OTHER_INCOME: "Other Income vs. VAT Treatment",
    ReconciliationKind.BANK_RECEIPTS_VS_SALES: "Customer receipts against revenue",
    ReconciliationKind.BANK_RECEIPTS_VS_RETURN: "Customer receipts against declared sales",
    ReconciliationKind.BANK_PAYMENTS_VS_PURCHASES: "Supplier payments against purchases",
    # Named for what each one reads, not for the subject they share. Left as
    # "Reverse-charge purchases", this one was a bare prefix of the listing
    # comparison below it, two rows apart on the same side - and the one that
    # is permanently held for want of a treatment classifier would have read as
    # the other one broken.
    ReconciliationKind.REVERSE_CHARGE_VS_RETURN: "Reverse-charge tax in the register",
    ReconciliationKind.RESTRICTED_INPUT_VS_RETURN: "Purchases with restricted input tax",
    ReconciliationKind.OUT_OF_PERIOD_PURCHASES: "Purchases dated outside the period",
    ReconciliationKind.CREDIT_NOTES_VS_SALES: "Credit notes against the sales they reduce",
    ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN: "Exempt purchases against their listing",
    ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN: "Reverse-charge purchases against their listing",
    ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES: "Reverse-charge box against all its sources",
    ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN: "Reverse-charge tax against the box",
    ReconciliationKind.PURCHASE_POPULATION_OVERLAP: "The same purchase on more than one file",
}
