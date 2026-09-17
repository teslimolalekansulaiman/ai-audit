"""Probes shipped with the platform.

These exist to prove the engine before anything else is allowed to author into
it. Each is a question a senior auditor asks that no single rule in the
catalogue answers - usually because it combines two facts the rules only check
separately, or because it asks about concentration rather than correctness.

Every one is reviewed like any other code, and carries
:attr:`ProbeOrigin.CATALOGUE` so it is never confused on screen with one a model
proposed.
"""

from decimal import Decimal

from ..domain.documents import DocumentKind
from ..investigation.enums import DatasetKind
from .spec import (
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeOrigin,
    ProbeShape,
    Side,
    Threshold,
    ThresholdOp,
)

#: Above this, one line is large enough that an unidentified counterparty is
#: worth asking about rather than filing as retail.
LARGE_INVOICE = Decimal("50000")

CATALOGUE: tuple[Probe, ...] = (
    Probe(
        key="zero-rated-concentration",
        title="Zero-rated sales concentrated in one customer",
        question="Of the sales carrying no VAT, how much goes to a single customer?",
        dataset=DatasetKind.SALES_REGISTER,
        shape=ProbeShape.CONCENTRATION,
        where=(Condition(ProbeField.VAT_CHARGED, CompareOp.EQ, Decimal("0")),),
        measure=ProbeField.AMOUNT_EXCL_VAT,
        group_by=ProbeField.COUNTERPARTY_TAX_ID,
        threshold=Threshold(ThresholdOp.GT, Decimal("0.25")),
        needs=(DocumentKind.EXPORT_DOCUMENTATION, DocumentKind.SALES_INVOICE),
        rationale=(
            "Zero-rating is established per supply, but it is mis-applied per relationship: "
            "one customer taking most of the zero-rated value is where a wrong treatment "
            "concentrates, and where the evidence is worth asking for first."
        ),
    ),
    Probe(
        key="unidentified-customer-value",
        title="Value invoiced to customers with no tax ID",
        question="How much was invoiced to customers the register does not identify?",
        dataset=DatasetKind.SALES_REGISTER,
        shape=ProbeShape.SHARE,
        where=(Condition(ProbeField.COUNTERPARTY_TAX_ID, CompareOp.IS_NULL),),
        measure=ProbeField.AMOUNT_EXCL_VAT,
        threshold=Threshold(ThresholdOp.GT, Decimal("0.05")),
        needs=(DocumentKind.SALES_INVOICE,),
        rationale=(
            "The register rules count these lines; this prices them. A handful of retail "
            "sales without a tax ID is ordinary. A material share of turnover is a different "
            "question, and only the value answers it."
        ),
    ),
    Probe(
        key="large-unidentified-supplier",
        title="Large purchases from suppliers with no tax ID",
        question="How many high-value purchases name no supplier tax ID?",
        dataset=DatasetKind.PURCHASE_REGISTER,
        shape=ProbeShape.COUNT,
        where=(
            Condition(ProbeField.COUNTERPARTY_TAX_ID, CompareOp.IS_NULL),
            Condition(ProbeField.AMOUNT_EXCL_VAT, CompareOp.GT, LARGE_INVOICE),
        ),
        measure=ProbeField.AMOUNT_EXCL_VAT,
        threshold=Threshold(ThresholdOp.GT, Decimal("0")),
        needs=(DocumentKind.PURCHASE_INVOICE, DocumentKind.PAYMENT_EVIDENCE),
        rationale=(
            "Input VAT is deductible on a valid tax invoice, which names the supplier. Two "
            "rules check the tax ID and the amount separately; the deduction risk sits where "
            "both are true at once."
        ),
    ),
    Probe(
        key="input-vat-concentration",
        title="Input VAT concentrated in one supplier",
        question="What share of input VAT claimed comes from a single supplier?",
        dataset=DatasetKind.PURCHASE_REGISTER,
        shape=ProbeShape.CONCENTRATION,
        where=(Condition(ProbeField.VAT_CHARGED, CompareOp.GT, Decimal("0")),),
        measure=ProbeField.VAT_CHARGED,
        group_by=ProbeField.COUNTERPARTY_TAX_ID,
        threshold=Threshold(ThresholdOp.GT, Decimal("0.40")),
        needs=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
        rationale=(
            "A deduction that rests mostly on one relationship rests on that supplier's "
            "invoices being valid. Where it concentrates is where to sample."
        ),
    ),
    Probe(
        key="credit-note-share",
        title="Credit notes as a share of sales",
        question="How much of the sales register is negative?",
        dataset=DatasetKind.SALES_REGISTER,
        shape=ProbeShape.SHARE,
        where=(Condition(ProbeField.AMOUNT_EXCL_VAT, CompareOp.LT, Decimal("0")),),
        measure=ProbeField.AMOUNT_EXCL_VAT,
        threshold=Threshold(ThresholdOp.LT, Decimal("-0.02")),
        needs=(DocumentKind.CREDIT_NOTE, DocumentKind.ADJUSTMENT_SCHEDULE),
        rationale=(
            "Credit notes reduce output VAT, so their share is the size of the adjustment "
            "the return depends on. A rule counts the negative lines; the share is what "
            "says whether they matter."
        ),
    ),
    Probe(
        key="imports-against-sales",
        title="Imported value against what was sold",
        question=(
            "How does the value of goods brought across the border compare with the value "
            "sold in the same period?"
        ),
        dataset=DatasetKind.CUSTOMS_IMPORT,
        shape=ProbeShape.COMPARE,
        measure=ProbeField.CUSTOMS_VALUE,
        against=Side(dataset=DatasetKind.SALES_REGISTER, measure=ProbeField.AMOUNT_EXCL_VAT),
        # Deliberately none. An import deduction is questionable where the goods
        # are not proportionate to what the business sells, and no authority
        # states the proportion - it turns on the trade, the period and what was
        # bought. A number written here to make the probe conclusive would be a
        # rule nobody wrote, so this measures and the auditor judges.
        threshold=None,
        needs=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
        rationale=(
            "Input tax on an import is deductible against the business's own activity, and "
            "the first thing that puts that in doubt is scale: goods arriving far in excess "
            "of anything sold are stock, capital equipment, or somebody else's. Each is a "
            "different answer and only one of them is a problem, so this measures the "
            "relationship and leaves the reading to the investigation. What the goods "
            "actually are is read from the declarations themselves, against the articles "
            "that restrict deduction - a question no arithmetic settles."
        ),
    ),
    Probe(
        key="single-day-sales",
        title="Sales concentrated on a single day",
        question="What share of the period's sales was invoiced on its busiest day?",
        dataset=DatasetKind.SALES_REGISTER,
        shape=ProbeShape.CONCENTRATION,
        measure=ProbeField.AMOUNT_EXCL_VAT,
        group_by=ProbeField.INVOICE_DATE,
        threshold=Threshold(ThresholdOp.GT, Decimal("0.15")),
        needs=(DocumentKind.SALES_INVOICE, DocumentKind.CONTRACT),
        rationale=(
            "Trading spreads across a period; batch-written entries do not. A day carrying a "
            "sixth of the quarter is either a real event with a contract behind it, or a "
            "ledger written after the fact."
        ),
    ),
)


def catalogue() -> tuple[Probe, ...]:
    """The shipped probes, all marked as coming from the catalogue."""
    return tuple(
        probe if probe.origin is ProbeOrigin.CATALOGUE else _as_catalogue(probe) for probe in CATALOGUE
    )


def _as_catalogue(probe: Probe) -> Probe:
    from dataclasses import replace

    return replace(probe, origin=ProbeOrigin.CATALOGUE)
