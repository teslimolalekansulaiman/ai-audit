"""What the VAT return declares, and the evidence each part of it needs.

A case holding only the return used to run nothing and ask for nothing: the
evidence plan was built from open issues, and with no registers there are none.
But the return is a list of populations - standard-rated sales, supplies to
government bodies, sales at the reduced rate, exports, exempt supplies, imports,
the reverse charge, adjustments, corrections - and each one is tested against a
different document. Which document a population needs is structure, the same
for every taxpayer: exports are tested against the export declarations whoever
made them. So that much is worked out here, in Python, from the return's own
lines.

**Not a checklist.** What is worked out here is the obvious dependency - a
population and the document it is normally tested against. Whether the
document is actually required on this case is weighed by the investigator,
which sees the return, the taxpayer's registered activity, why the case was
opened and what the case already holds; it can set a dependency aside with a
stated reason, raise or lower its priority with a stated reason, or propose
evidence nothing here names. With no model to weigh them, the dependencies
stand as proposals and say that nobody has weighed them.

**Only what is material and unresolved.** A population is assessed against
materiality - the lower of the absolute figure and a share of the sales the
return declares - on the tax that turns on it: the VAT declared or claimed, or
for a relief, the VAT the line would carry at the standard rate. A nil line has
nothing to evidence and is listed as nil. A line below a quarter of materiality
is listed with its figure and not asked for. A document the case already holds,
or has asked for and not yet received, is not asked for again.

Every investigation runs this, not only a case holding the return alone: a
case with every register and no export declarations still has exports nothing
can test.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind, DocumentPack
from ..domain.money import ZERO, MaterialityPolicy, quantise, standard_rate_on
from ..domain.vat_return import BOXES_BY_KEY, GOVERNMENT_LINE_WORDINGS, INPUT_VAT_BOXES, OUTPUT_VAT_BOXES
from ..rag.text import fold
from ..rules.registry import ReturnLineView, ReturnView
from .enums import ParseStatus, Priority, RequestItemStatus, RequestStatus


class Treatment(StrEnum):
    """What a line of the return is, as far as evidence goes."""

    STANDARD = "STANDARD"
    REDUCED_RATE = "REDUCED_RATE"
    GOVERNMENT = "GOVERNMENT"
    CITIZEN_SERVICES = "CITIZEN_SERVICES"
    ZERO_RATED = "ZERO_RATED"
    EXPORT = "EXPORT"
    EXEMPT = "EXEMPT"
    PURCHASE_STANDARD = "PURCHASE_STANDARD"
    PURCHASE_REDUCED_RATE = "PURCHASE_REDUCED_RATE"
    IMPORT_AT_CUSTOMS = "IMPORT_AT_CUSTOMS"
    REVERSE_CHARGE = "REVERSE_CHARGE"
    ZERO_RATED_PURCHASE = "ZERO_RATED_PURCHASE"
    EXEMPT_PURCHASE = "EXEMPT_PURCHASE"
    SALES_ADJUSTMENT = "SALES_ADJUSTMENT"
    PURCHASE_ADJUSTMENT = "PURCHASE_ADJUSTMENT"
    CORRECTION = "CORRECTION"
    CREDIT_BROUGHT_FORWARD = "CREDIT_BROUGHT_FORWARD"
    REFUND = "REFUND"
    POSITION = "POSITION"


TREATMENT_LABELS: dict[Treatment, str] = {
    Treatment.STANDARD: "Standard-rated sales",
    Treatment.REDUCED_RATE: "Sales at the reduced rate",
    Treatment.GOVERNMENT: "Supplies to government bodies",
    Treatment.CITIZEN_SERVICES: "Private healthcare and education supplied to citizens",
    Treatment.ZERO_RATED: "Zero-rated domestic sales",
    Treatment.EXPORT: "Exports",
    Treatment.EXEMPT: "Exempt sales",
    Treatment.PURCHASE_STANDARD: "Standard-rated domestic purchases",
    Treatment.PURCHASE_REDUCED_RATE: "Purchases at the reduced rate",
    Treatment.IMPORT_AT_CUSTOMS: "Imports, VAT paid at customs",
    Treatment.REVERSE_CHARGE: "Imports and services under the reverse charge",
    Treatment.ZERO_RATED_PURCHASE: "Zero-rated purchases",
    Treatment.EXEMPT_PURCHASE: "Exempt purchases",
    Treatment.SALES_ADJUSTMENT: "Adjustments to sales",
    Treatment.PURCHASE_ADJUSTMENT: "Adjustments to purchases",
    Treatment.CORRECTION: "Corrections from previous periods",
    Treatment.CREDIT_BROUGHT_FORWARD: "VAT credit carried forward",
    Treatment.REFUND: "A refund claimed for the period",
    Treatment.POSITION: "The VAT position declared",
}


@dataclass(frozen=True, slots=True)
class Need:
    """One document a population is normally tested against, and what it lets the audit do."""

    document: DocumentKind
    procedure: str


#: The obvious dependencies: what each kind of line is normally tested
#: against. KSA's own form and its VAT mechanics, the same for every taxpayer -
#: never a sector, an activity or an accounting system. The investigator weighs
#: each one on the case in front of it; this says only where to start.
NEEDS: dict[Treatment, tuple[Need, ...]] = {
    Treatment.STANDARD: (
        Need(
            DocumentKind.SALES_REGISTER,
            "agree the sales declared at the standard rate to the sales recorded, and draw the invoices "
            "to test from them",
        ),
    ),
    Treatment.REDUCED_RATE: (
        Need(DocumentKind.SALES_REGISTER, "identify the sales charged at the reduced rate"),
        Need(
            DocumentKind.CONTRACT,
            "test whether the reduced rate applies, from the contracts it was charged under, with their "
            "dates and terms",
        ),
    ),
    Treatment.GOVERNMENT: (
        Need(DocumentKind.SALES_REGISTER, "identify the supplies made to government bodies"),
        Need(
            DocumentKind.CONTRACT,
            "test the treatment and the time of supply of the supplies to government bodies, from their "
            "contracts",
        ),
    ),
    Treatment.CITIZEN_SERVICES: (
        Need(DocumentKind.SALES_REGISTER, "identify the supplies reported as made to citizens"),
        Need(
            DocumentKind.SUPPORTING_SCHEDULE,
            "test the treatment of each supply reported in box 2, from a listing identifying each "
            "recipient's eligibility",
        ),
    ),
    Treatment.ZERO_RATED: (
        Need(DocumentKind.SALES_REGISTER, "identify the zero-rated sales and the basis stated for each"),
        Need(
            DocumentKind.SUPPORTING_SCHEDULE,
            "test the condition each zero-rated supply relies on, from the evidence held for it",
        ),
    ),
    Treatment.EXPORT: (
        Need(DocumentKind.TAXPAYER_EXPORTS, "list the exports as the taxpayer recorded them"),
        Need(DocumentKind.CUSTOMS_EXPORT, "agree the exports to the declarations customs cleared"),
        Need(
            DocumentKind.EXPORT_DOCUMENTATION,
            "test that the goods zero-rated as exports left the Kingdom",
        ),
    ),
    Treatment.EXEMPT: (
        Need(DocumentKind.SALES_REGISTER, "identify the exempt supplies"),
        Need(
            DocumentKind.CONTRACT,
            "test the exemption from the contracts or terms the supplies were made under",
        ),
    ),
    Treatment.PURCHASE_STANDARD: (
        Need(
            DocumentKind.PURCHASE_REGISTER,
            "agree the input tax claimed to the purchases recorded, and draw the invoices to test from them",
        ),
    ),
    Treatment.PURCHASE_REDUCED_RATE: (
        Need(DocumentKind.PURCHASE_REGISTER, "identify the purchases charged at the reduced rate"),
        Need(
            DocumentKind.CONTRACT,
            "test whether the reduced rate applies, from the contracts it was charged under",
        ),
    ),
    Treatment.IMPORT_AT_CUSTOMS: (
        Need(DocumentKind.TAXPAYER_IMPORTS, "list the imports as the taxpayer recorded them"),
        Need(
            DocumentKind.CUSTOMS_IMPORT, "agree the value and the VAT paid at the border to the declarations"
        ),
        Need(DocumentKind.PAYMENT_EVIDENCE, "test that the VAT claimed was paid at customs"),
    ),
    Treatment.REVERSE_CHARGE: (
        Need(
            DocumentKind.REVERSE_CHARGE_PURCHASES,
            "list the purchases accounted for under the reverse charge, line by line",
        ),
        Need(
            DocumentKind.PURCHASE_INVOICE,
            "test the reverse charge from the foreign suppliers' invoices for what was accounted for",
        ),
    ),
    Treatment.ZERO_RATED_PURCHASE: (
        Need(DocumentKind.PURCHASE_REGISTER, "identify the purchases treated as zero-rated"),
    ),
    Treatment.EXEMPT_PURCHASE: (
        Need(DocumentKind.EXEMPT_PURCHASES, "list the purchases treated as exempt, line by line"),
    ),
    Treatment.SALES_ADJUSTMENT: (
        Need(DocumentKind.CREDIT_NOTE, "test the adjustment from the credit and debit notes behind it"),
        Need(DocumentKind.ADJUSTMENT_SCHEDULE, "list the adjustments by line, with the document behind each"),
    ),
    Treatment.PURCHASE_ADJUSTMENT: (
        Need(DocumentKind.CREDIT_NOTE, "test the adjustment from the suppliers' credit and debit notes"),
        Need(DocumentKind.ADJUSTMENT_SCHEDULE, "list the adjustments by line, with the document behind each"),
    ),
    Treatment.CORRECTION: (
        Need(
            DocumentKind.ADJUSTMENT_SCHEDULE,
            "establish what the correction relates to and how it was calculated",
        ),
        Need(DocumentKind.PREVIOUS_VAT_RETURN, "read the return being corrected"),
    ),
    Treatment.CREDIT_BROUGHT_FORWARD: (
        Need(
            DocumentKind.PREVIOUS_VAT_RETURN, "agree the credit brought forward to the returns it came from"
        ),
    ),
    Treatment.REFUND: (
        Need(
            DocumentKind.BANK_STATEMENT,
            "test that the purchases behind the refund claimed were paid",
        ),
    ),
}

#: The input tax apportionment, wanted where exempt supplies are made and input
#: tax is claimed: the two together are what apportionment is about.
APPORTIONMENT = Need(
    DocumentKind.ADJUSTMENT_SCHEDULE,
    "test the input tax claimed against the exempt supplies made, from the apportionment working",
)
#: The books, wanted wherever tax is declared at all.
BOOKS = Need(
    DocumentKind.TRIAL_BALANCE,
    "agree the output tax, the input tax and the sales declared to the taxpayer's books",
)
#: The money, wanted where the sales declared are material: what was received is
#: the independent side of a test that the sales declared are complete.
RECEIPTS = Need(
    DocumentKind.BANK_STATEMENT,
    "test that the sales declared are complete against the money received",
)

#: Treatments that reduce the tax due, and whose risk is the relief itself.
_RELIEF_ON_SALES = frozenset(
    {Treatment.ZERO_RATED, Treatment.EXPORT, Treatment.EXEMPT, Treatment.CITIZEN_SERVICES}
)
#: Purchases that claim no tax: under-claiming is no risk to the revenue, so
#: they are never asked about above MEDIUM.
_NO_CLAIM = frozenset({Treatment.ZERO_RATED_PURCHASE, Treatment.EXEMPT_PURCHASE})
_INPUT = frozenset(
    {
        Treatment.PURCHASE_STANDARD,
        Treatment.PURCHASE_REDUCED_RATE,
        Treatment.IMPORT_AT_CUSTOMS,
        Treatment.REVERSE_CHARGE,
    }
)

_ORDER = {Priority.CRITICAL: 0, Priority.HIGH: 1, Priority.MEDIUM: 2, Priority.LOW: 3}
_UP = {Priority.MEDIUM: Priority.HIGH, Priority.HIGH: Priority.CRITICAL, Priority.CRITICAL: Priority.CRITICAL}


def higher(one: Priority | None, other: Priority | None) -> Priority | None:
    if one is None:
        return other
    if other is None:
        return one
    return one if _ORDER[one] <= _ORDER[other] else other


@dataclass(slots=True)
class Population:
    """One line of the return, or one fact about the position, with what it puts at stake."""

    key: str
    box_code: str
    #: The line's number as the form gives it - "1.3" - or the box's.
    line_code: str
    #: The line as the return words it.
    label: str
    treatment: Treatment
    amount: Decimal | None
    vat: Decimal | None
    adjustment: Decimal | None
    #: The tax that turns on this population being right, and how it was taken.
    at_stake: Decimal
    at_stake_basis: str
    #: None below the planning threshold, where nothing is asked for.
    priority: Priority | None
    priority_reason: str
    needs: tuple[Need, ...]

    @property
    def name(self) -> str:
        return f"line {self.line_code} - {TREATMENT_LABELS[self.treatment].lower()}"

    def as_json(self) -> dict:
        return {
            "key": self.key,
            "box": self.box_code,
            "line": self.line_code,
            "label": self.label,
            "treatment": self.treatment.value,
            "treatment_label": TREATMENT_LABELS[self.treatment],
            "amount": _text(self.amount),
            "vat": _text(self.vat),
            "adjustment": _text(self.adjustment),
            "at_stake": str(self.at_stake),
            "at_stake_basis": self.at_stake_basis,
            "priority": self.priority.value if self.priority else None,
            "priority_reason": self.priority_reason,
        }


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


@dataclass(slots=True)
class Assessment:
    """The return's populations, measured, before anything is known about the evidence."""

    materiality: Decimal
    materiality_basis: str
    populations: list[Population] = field(default_factory=list)
    #: Lines the return states as nil, by name: nothing to evidence.
    nil: list[str] = field(default_factory=list)
    #: Rows the return states that no box on the form matched.
    not_read: list[str] = field(default_factory=list)
    #: False where the return was read before its rows were kept apart, so
    #: each box is assessed as one population.
    lines_kept: bool = True


# --------------------------------------------------------------- the populations
def _is_government(label: str) -> bool:
    folded = fold(label or "")
    return any(fold(wording) in folded for wording in GOVERNMENT_LINE_WORDINGS)


def _treatment(key: str, line: ReturnLineView, standard: Decimal) -> Treatment:
    reduced = line.rate is not None and ZERO < line.rate < standard
    if key == "standard_rated_sales":
        if _is_government(line.label):
            return Treatment.GOVERNMENT
        return Treatment.REDUCED_RATE if reduced else Treatment.STANDARD
    if key == "standard_rated_purchases":
        return Treatment.PURCHASE_REDUCED_RATE if reduced else Treatment.PURCHASE_STANDARD
    return {
        "citizen_healthcare_education": Treatment.CITIZEN_SERVICES,
        "zero_rated_domestic_sales": Treatment.ZERO_RATED,
        "exports": Treatment.EXPORT,
        "exempt_sales": Treatment.EXEMPT,
        "imports_vat_at_customs": Treatment.IMPORT_AT_CUSTOMS,
        "imports_reverse_charge": Treatment.REVERSE_CHARGE,
        "zero_rated_purchases": Treatment.ZERO_RATED_PURCHASE,
        "exempt_purchases": Treatment.EXEMPT_PURCHASE,
    }[key]


#: The boxes whose lines are populations, in the form's order.
_LINE_BOXES: tuple[str, ...] = (
    "standard_rated_sales",
    "citizen_healthcare_education",
    "zero_rated_domestic_sales",
    "exports",
    "exempt_sales",
    "standard_rated_purchases",
    "imports_vat_at_customs",
    "imports_reverse_charge",
    "zero_rated_purchases",
    "exempt_purchases",
)


def _nil(value: Decimal | None) -> bool:
    return value is None or value == 0


def _at_stake(treatment: Treatment, line: ReturnLineView, standard: Decimal) -> tuple[Decimal, str]:
    """The tax that turns on the line being right, and in words how it was taken."""
    amount = abs(line.amount or ZERO)
    if treatment in _RELIEF_ON_SALES and treatment is not Treatment.CITIZEN_SERVICES:
        return quantise(
            amount * standard
        ), f"the VAT the line would carry at the standard rate of {standard:.0%}"
    if treatment in _NO_CLAIM:
        return quantise(
            amount * standard
        ), f"the VAT the line would carry at the standard rate of {standard:.0%}"
    if treatment in (Treatment.REDUCED_RATE, Treatment.PURCHASE_REDUCED_RATE) and line.rate is not None:
        return (
            quantise(amount * (standard - line.rate)),
            f"the difference between the reduced rate of {line.rate:.0%} and the standard rate",
        )
    claimed = "claimed" if treatment in _INPUT else "declared"
    return quantise(abs(line.vat or ZERO)), f"the VAT {claimed} on the line"


def _priority(
    at_stake: Decimal, materiality: Decimal, treatment: Treatment, *, refund: bool
) -> tuple[Priority | None, str]:
    """HIGH at materiality, MEDIUM from a quarter of it, nothing asked for below."""
    if at_stake >= materiality:
        priority, reason = Priority.HIGH, f"at least the materiality of SAR {materiality:,.2f}"
    elif at_stake >= quantise(materiality / 4):
        priority, reason = (
            Priority.MEDIUM,
            f"at least a quarter of the materiality of SAR {materiality:,.2f}",
        )
    else:
        return None, f"below a quarter of the materiality of SAR {materiality:,.2f}, so not asked for"
    if treatment in _NO_CLAIM and priority is Priority.HIGH:
        priority, reason = Priority.MEDIUM, reason + "; no tax is claimed on it, so no higher than medium"
    if refund and treatment in _INPUT:
        priority, reason = _UP[priority], reason + "; raised because the period claims a refund"
    return priority, reason


def _materiality(vat_return: ReturnView, policy: MaterialityPolicy) -> tuple[Decimal, str]:
    turnover = vat_return.amount("total_sales")
    if turnover is None:
        parts = [vat_return.amount(key) for key in _LINE_BOXES[:5]]
        stated = [value for value in parts if value is not None]
        turnover = sum(stated, ZERO) if stated else None
    if turnover is None or turnover <= 0:
        return policy.absolute, f"SAR {policy.absolute:,.2f}, as the return declares no sales"
    threshold = policy.threshold(turnover)
    return threshold, (
        f"the lower of SAR {policy.absolute:,.2f} and {policy.percentage:.1%} of the SAR {turnover:,.2f} "
        "of sales declared"
    )


def assess(
    vat_return: ReturnView,
    *,
    when: date | None = None,
    policy: MaterialityPolicy | None = None,
) -> Assessment:
    """The return's populations, each measured against materiality, with the documents it needs.

    Pure: the return in, the populations out. What the case already holds is
    the next step's question, so that this can be tested without a case.
    """
    policy = policy or MaterialityPolicy()
    period = when or vat_return.period_to or vat_return.period_from
    standard = standard_rate_on(period) if period is not None else standard_rate_on(date.today())
    materiality, basis = _materiality(vat_return, policy)
    found = Assessment(materiality=materiality, materiality_basis=basis)
    found.not_read = list(vat_return.unread)

    net = vat_return.vat("net_vat_due")
    if net is None:
        net = vat_return.amount("net_vat_due")
    refund = net is not None and net < 0

    output = sum((vat_return.vat(key) or ZERO for key in OUTPUT_VAT_BOXES), ZERO)
    inputs = sum((vat_return.vat(key) or ZERO for key in INPUT_VAT_BOXES), ZERO)

    for key in _LINE_BOXES:
        box = BOXES_BY_KEY[key]
        for index, line in enumerate(vat_return.lines(key)):
            if line.whole_box:
                found.lines_kept = False
            code = line.code or box.code
            if _nil(line.amount) and _nil(line.vat) and _nil(line.adjustment):
                found.nil.append(f"{code} {line.label if not line.whole_box else box.label}")
                continue
            treatment = _treatment(key, line, standard)
            stake, stake_basis = _at_stake(treatment, line, standard)
            priority, reason = _priority(stake, materiality, treatment, refund=refund)
            needs = NEEDS[treatment]
            if treatment is Treatment.EXEMPT and inputs > 0:
                needs = (*needs, APPORTIONMENT)
            found.populations.append(
                Population(
                    key=f"{code}#{index}" if len(vat_return.lines(key)) > 1 and not line.code else code,
                    box_code=box.code,
                    line_code=code,
                    label=line.label if not line.whole_box else box.label,
                    treatment=treatment,
                    amount=line.amount,
                    vat=line.vat,
                    adjustment=line.adjustment,
                    at_stake=stake,
                    at_stake_basis=stake_basis,
                    priority=priority,
                    priority_reason=reason,
                    needs=needs,
                )
            )
            if not _nil(line.adjustment):
                found.populations.append(_adjustment(key, code, line, standard, materiality, refund=refund))

    for key, treatment in (
        ("previous_period_corrections", Treatment.CORRECTION),
        ("credit_carried_forward", Treatment.CREDIT_BROUGHT_FORWARD),
    ):
        figure = vat_return.vat(key)
        if figure is None:
            figure = vat_return.amount(key)
        box = BOXES_BY_KEY[key]
        if _nil(figure):
            found.nil.append(f"{box.code} {box.label}")
            continue
        stake = quantise(abs(figure))
        priority, reason = _priority(stake, materiality, treatment, refund=False)
        found.populations.append(
            Population(
                key=box.code,
                box_code=box.code,
                line_code=box.code,
                label=box.label,
                treatment=treatment,
                amount=None,
                vat=figure,
                adjustment=None,
                at_stake=stake,
                at_stake_basis="the figure the box states",
                priority=priority,
                priority_reason=reason,
                needs=NEEDS[treatment],
            )
        )

    if refund:
        stake = quantise(abs(net))
        priority, reason = _priority(stake, materiality, Treatment.REFUND, refund=False)
        found.populations.append(
            Population(
                key="16",
                box_code="16",
                line_code="16",
                label=BOXES_BY_KEY["net_vat_due"].label,
                treatment=Treatment.REFUND,
                amount=None,
                vat=net,
                adjustment=None,
                at_stake=stake,
                at_stake_basis="the refund claimed",
                priority=priority,
                priority_reason=reason,
                needs=NEEDS[Treatment.REFUND],
            )
        )

    declared = max(output, inputs)
    sales_taxed = sum(
        (
            population.at_stake
            for population in found.populations
            if population.treatment in (Treatment.STANDARD, Treatment.GOVERNMENT, Treatment.REDUCED_RATE)
        ),
        ZERO,
    )
    position_needs: list[Need] = []
    if declared > 0:
        position_needs.append(BOOKS)
    if sales_taxed >= quantise(materiality / 4):
        position_needs.append(RECEIPTS)
    if position_needs:
        priority, reason = _priority(quantise(declared), materiality, Treatment.POSITION, refund=False)
        found.populations.append(
            Population(
                key="position",
                box_code="13",
                line_code="13",
                label="Output tax, input tax and sales declared",
                treatment=Treatment.POSITION,
                amount=vat_return.amount("total_sales"),
                vat=net,
                adjustment=None,
                at_stake=quantise(declared),
                at_stake_basis="the larger of the output tax declared and the input tax claimed",
                priority=priority,
                priority_reason=reason,
                needs=tuple(position_needs),
            )
        )
    return found


def _adjustment(
    key: str, code: str, line: ReturnLineView, standard: Decimal, materiality: Decimal, *, refund: bool
) -> Population:
    sales = key in _LINE_BOXES[:5]
    treatment = Treatment.SALES_ADJUSTMENT if sales else Treatment.PURCHASE_ADJUSTMENT
    rate = line.rate if line.rate is not None else standard
    stake = quantise(abs(line.adjustment) * rate)
    priority, reason = _priority(stake, materiality, treatment, refund=refund)
    return Population(
        key=f"adj:{code}",
        box_code=BOXES_BY_KEY[key].code,
        line_code=code,
        label=f"Adjustment to {line.label or BOXES_BY_KEY[key].label}",
        treatment=treatment,
        amount=line.adjustment,
        vat=None,
        adjustment=line.adjustment,
        at_stake=stake,
        at_stake_basis=f"the VAT on the adjustment at {rate:.0%}",
        priority=priority,
        priority_reason=reason,
        needs=NEEDS[treatment],
    )


# ------------------------------------------------------------------ what is held
class Holding(StrEnum):
    """Where the case stands on one document a population needs."""

    HELD = "HELD"
    OUTSTANDING = "OUTSTANDING"
    TO_REQUEST = "TO_REQUEST"
    BELOW_THRESHOLD = "BELOW_THRESHOLD"
    #: Weighed by the investigator and judged not required on this case.
    SET_ASIDE = "SET_ASIDE"


@dataclass(slots=True)
class Availability:
    """What the case holds, and what it has asked for and not yet received, by document."""

    held: dict[DocumentKind, str] = field(default_factory=dict)
    outstanding: dict[DocumentKind, str] = field(default_factory=dict)
    #: Received, and judged not to answer what was asked.
    insufficient: dict[DocumentKind, str] = field(default_factory=dict)


async def availability(session: AsyncSession, case_id: uuid.UUID) -> Availability:
    """The documents a population could be tested against today, and the ones on their way.

    A tabular document counts where it parsed: a file attached and unreadable
    is not evidence held. Any other kind counts where a copy is attached and
    not superseded. A document asked for and not yet received is outstanding,
    and a request for it again would be the same request twice.
    """
    from ..models import CaseDocument
    from .ingestion import DOCUMENT_TO_DATASET
    from .models import Dataset, RequestItem, TaxpayerRequest

    found = Availability()
    datasets = (
        await session.execute(
            select(Dataset).where(
                Dataset.case_id == case_id,
                Dataset.is_current.is_(True),
                Dataset.parse_status == ParseStatus.PARSED,
            )
        )
    ).scalars()
    by_dataset = {dataset.kind: dataset for dataset in datasets}
    for document, dataset_kind in DOCUMENT_TO_DATASET.items():
        dataset = by_dataset.get(dataset_kind)
        if dataset is None:
            continue
        rows = dataset.row_count or 0
        found.held[document] = (
            f"{_label(document)} is on the case" + (f", {rows:,} row(s)" if rows else "") + "."
        )

    attached = (
        await session.execute(
            select(CaseDocument.document_kind).where(
                CaseDocument.case_id == case_id,
                CaseDocument.superseded_by.is_(None),
                CaseDocument.pack != DocumentPack.OUTBOUND,
            )
        )
    ).scalars()
    for kind in set(attached):
        if kind in DOCUMENT_TO_DATASET or kind is DocumentKind.OTHER:
            continue
        found.held.setdefault(kind, f"{_label(kind)} is attached to the case.")

    asked = (
        await session.execute(
            select(RequestItem, TaxpayerRequest)
            .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
            .where(
                TaxpayerRequest.case_id == case_id,
                TaxpayerRequest.status != RequestStatus.CLOSED,
                RequestItem.document_kind.is_not(None),
            )
        )
    ).all()
    for item, request in asked:
        if item.status is RequestItemStatus.OUTSTANDING:
            found.outstanding.setdefault(
                item.document_kind,
                f"Asked for in {request.request_number}"
                + (" (not yet sent)" if request.status is RequestStatus.DRAFT else "")
                + " and not yet received.",
            )
        elif item.status is RequestItemStatus.INSUFFICIENT:
            found.insufficient.setdefault(
                item.document_kind,
                f"Received against {request.request_number} and judged not to answer what was asked.",
            )
    return found


def _label(document: DocumentKind) -> str:
    return DOCUMENT_KIND_LABELS.get(document, document.value)


def holding(population: Population, need: Need, available: Availability) -> tuple[Holding, str]:
    """Where the case stands on one document one population needs, and why."""
    if need.document in available.held:
        return Holding.HELD, available.held[need.document]
    if need.document in available.outstanding:
        return Holding.OUTSTANDING, available.outstanding[need.document]
    if population.priority is None:
        return Holding.BELOW_THRESHOLD, population.priority_reason
    note = available.insufficient.get(need.document, "")
    return Holding.TO_REQUEST, note


# -------------------------------------------------------------- what to ask for
@dataclass(slots=True)
class Planned:
    """One document to ask for, and every population it would let the audit test."""

    document: DocumentKind
    priority: Priority
    populations: list[Population] = field(default_factory=list)
    procedures: list[str] = field(default_factory=list)
    note: str = ""

    def label(self) -> str:
        return _label(self.document)

    @property
    def proves(self) -> str:
        return "; ".join(dict.fromkeys(self.procedures)).capitalize()

    @property
    def rationale(self) -> str:
        lines = "; ".join(_described(population) for population in self.populations)
        held = f" {self.note}" if self.note else ""
        return f"The return declares {lines}. Nothing on the case lets this be tested.{held}"

    def scope_populations(self) -> list[dict]:
        return [population.as_json() for population in self.populations]


def _described(population: Population) -> str:
    figure = population.amount if population.amount is not None else population.vat
    said = f"SAR {figure:,.2f}" if figure is not None else "a figure"
    vat = (
        f" with VAT of SAR {population.vat:,.2f}"
        if population.vat not in (None, ZERO) and population.amount is not None
        else ""
    )
    return f"{population.name} of {said}{vat} ({population.priority_reason})"


def plan(assessment: Assessment, available: Availability, *, set_aside: Sequence[str] = ()) -> list[Planned]:
    """The documents to ask for: one per kind, carrying every population that needs it.

    Only for a population at or above the planning threshold, and only for a
    document the case neither holds nor has outstanding. ``set_aside`` names
    the population/document pairs the investigator judged not required, as
    ``"<population key>|<document>"``.
    """
    dropped = set(set_aside)
    planned: dict[DocumentKind, Planned] = {}
    for population in assessment.populations:
        for need in population.needs:
            state, note = holding(population, need, available)
            if state is not Holding.TO_REQUEST:
                continue
            if f"{population.key}|{need.document.value}" in dropped:
                continue
            entry = planned.get(need.document)
            if entry is None:
                entry = planned[need.document] = Planned(document=need.document, priority=population.priority)
            entry.priority = higher(entry.priority, population.priority)
            if population not in entry.populations:
                entry.populations.append(population)
            entry.procedures.append(need.procedure)
            if note and not entry.note:
                entry.note = note
    return sorted(planned.values(), key=lambda entry: (_ORDER[entry.priority], entry.document.value))


def as_json(
    assessment: Assessment,
    available: Availability,
    *,
    decisions: dict[str, dict] | None = None,
) -> dict:
    """The assessment as the round keeps it and the screen reads it.

    ``decisions`` are the investigator's, keyed ``"<population key>|<document>"``:
    ``{"required": bool, "why": str, "priority": str | None}``.
    """
    decided = decisions or {}
    populations = []
    for population in assessment.populations:
        needs = []
        for need in population.needs:
            state, note = holding(population, need, available)
            decision = decided.get(f"{population.key}|{need.document.value}")
            if state is Holding.TO_REQUEST and decision is not None and not decision.get("required", True):
                state, note = Holding.SET_ASIDE, str(decision.get("why") or "")
            needs.append(
                {
                    "document": need.document.value,
                    "label": _label(need.document),
                    "procedure": need.procedure,
                    "state": state.value,
                    "note": note,
                    "weighed": decision is not None,
                    "why": str(decision.get("why") or "") if decision else "",
                }
            )
        populations.append({**population.as_json(), "needs": needs})
    return {
        "materiality": str(assessment.materiality),
        "materiality_basis": assessment.materiality_basis,
        "populations": populations,
        "nil": list(assessment.nil),
        "not_read": list(assessment.not_read),
        "lines_kept": assessment.lines_kept,
    }


# ------------------------------------------------------------- the weighing
async def weigh(session: AsyncSession, round_, weighing, *, unweighed: str = "") -> None:
    """The investigator's judgement, applied to what the return asked for.

    The dependencies are the engine's; whether each is needed on this case is
    the investigator's to weigh, and what is asked is the auditor's. So:

    - a document judged not required, for every line it was proposed for,
      stays on the plan as set aside with the reason - never deleted, so the
      auditor can ask for it anyway - and a document still needed by another
      line stays proposed;
    - a priority changes only where the investigator gave one with a reason,
      and the plan records what it was before;
    - a document added for a line is proposed as the investigation's, unless
      the case holds it or has asked for it, and joins a request for the same
      document already proposed rather than becoming a second one;
    - nothing the auditor has already decided is touched.

    ``weighing`` is None where the investigator did not report; the assessment
    then says why nothing was weighed, so the plan does not read as weighed.
    """
    from ..models import AuditCase
    from .enums import EventType, RecommendationOrigin, RecommendationStatus
    from .models import EvidenceRecommendation, InvestigationEvent

    stored = dict(round_.evidence_assessment or {})
    if not stored.get("populations"):
        return
    if weighing is None:
        stored["weighing"] = {"weighed": False, "note": unweighed}
        round_.evidence_assessment = stored
        return

    decisions = {decision.candidate: decision for decision in weighing.decisions}
    available = await availability(session, round_.case_id)
    populations: list[dict] = []
    for population in stored["populations"]:
        needs = []
        for need in population.get("needs") or []:
            decision = decisions.get(f"{population['key']}|{need['document']}")
            if decision is not None:
                need = {**need, "weighed": True, "why": decision.why}
                if not decision.required and need["state"] == Holding.TO_REQUEST.value:
                    need["state"] = Holding.SET_ASIDE.value
                if decision.priority:
                    need["priority"] = decision.priority
            needs.append(need)
        for addition in weighing.additions:
            if addition.population != population["key"]:
                continue
            state, note = _held(addition.document, available)
            needs.append(
                {
                    "document": addition.document.value,
                    "label": _label(addition.document),
                    "procedure": addition.why,
                    "state": state.value,
                    "note": note,
                    "weighed": True,
                    "why": addition.why,
                    "added": True,
                }
            )
        populations.append({**population, "needs": needs})
    by_key = {population["key"]: population for population in populations}

    records = {
        record.document_kind: record
        for record in (
            await session.execute(
                select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == round_.id)
            )
        ).scalars()
    }
    set_aside = moved = added = 0
    for document, record in records.items():
        served = [entry for entry in (record.scope or {}).get("populations") or [] if isinstance(entry, dict)]
        if (
            not served
            or record.flag_state_id is not None
            or record.status is not RecommendationStatus.PROPOSED
            or record.origin is not RecommendationOrigin.SYSTEM
        ):
            continue
        verdicts = [decisions.get(f"{entry['key']}|{document.value}") for entry in served]
        if all(verdict is not None and not verdict.required for verdict in verdicts):
            record.status = RecommendationStatus.REJECTED
            record.scope = {
                **record.scope,
                "set_aside": {
                    "why": " ".join(dict.fromkeys(verdict.why for verdict in verdicts if verdict)),
                    "by": "investigation",
                },
            }
            set_aside += 1
            continue
        still = [
            (entry, verdict)
            for entry, verdict in zip(served, verdicts, strict=True)
            if verdict is None or verdict.required
        ]
        wanted: Priority | None = None
        for entry, verdict in still:
            said = verdict.priority if verdict is not None and verdict.priority else entry.get("priority")
            if said:
                wanted = higher(wanted, Priority(said))
        if wanted is not None and wanted is not record.priority:
            reasons = [verdict.why for _, verdict in still if verdict is not None and verdict.priority]
            if reasons:
                record.scope = {
                    **record.scope,
                    "priority_change": {
                        "from": record.priority.value,
                        "to": wanted.value,
                        "why": " ".join(dict.fromkeys(reasons)),
                    },
                }
                record.priority = wanted
                moved += 1

    case = await session.get(AuditCase, round_.case_id)
    period = {
        "from": case.tax_period_from.isoformat() if case and case.tax_period_from else None,
        "to": case.tax_period_to.isoformat() if case and case.tax_period_to else None,
    }
    for addition in weighing.additions:
        population = by_key.get(addition.population)
        state, _ = _held(addition.document, available)
        if population is None or state is not Holding.TO_REQUEST:
            continue
        line = {key: value for key, value in population.items() if key != "needs"}
        name = f"line {population.get('line') or population['key']} - {population.get('treatment_label', '')}"
        record = records.get(addition.document)
        if record is not None:
            # One request for the document, serving one more line. Not into a
            # request the auditor or the investigation already turned down.
            if record.status is RecommendationStatus.REJECTED:
                continue
            lines = list((record.scope or {}).get("populations") or [])
            if all(entry.get("key") != population["key"] for entry in lines):
                record.scope = {**(record.scope or {}), "populations": [*lines, line]}
                record.expected_resolution = (
                    f"{record.expected_resolution} Also lets {name.lower()} be tested "
                    f"(added by the investigation: {addition.why})"
                ).strip()
            continue
        record = EvidenceRecommendation(
            round_id=round_.id,
            flag_state_id=None,
            document_kind=addition.document,
            proves=addition.why,
            expected_resolution=f"Lets {name.lower()} be tested against the return.",
            rationale=f"Proposed by the investigation for {name.lower()}: {addition.why}",
            scope={"populations": [line], "period": period},
            population_count=0,
            population_value=None,
            sample_count=0,
            sampling_method="FULL_POPULATION",
            sampling_criteria=["PERIOD"],
            priority=Priority(addition.priority),
            status=RecommendationStatus.PROPOSED,
            origin=RecommendationOrigin.INVESTIGATION,
        )
        session.add(record)
        records[addition.document] = record
        added += 1
        session.add(
            InvestigationEvent(
                case_id=round_.case_id,
                round_number=round_.round_number,
                event_type=EventType.EVIDENCE_RECOMMENDED,
                title=f"Recommended by the investigation: {_label(addition.document)}",
                detail={"population": addition.population, "priority": addition.priority},
            )
        )

    weighed = len(decisions) + len(weighing.additions)
    stored["populations"] = populations
    stored["weighing"] = {
        "weighed": True,
        "note": (
            f"Weighed by the investigation: {len(decisions)} decision(s) on the documents proposed, "
            f"{set_aside} set aside, {moved} re-prioritised and {added} added."
            if weighed
            else "The investigation reported and decided nothing about these documents, so they stand "
            "as the platform proposed them."
        ),
    }
    round_.evidence_assessment = stored
    await session.flush()


def _held(document: DocumentKind, available: Availability) -> tuple[Holding, str]:
    if document in available.held:
        return Holding.HELD, available.held[document]
    if document in available.outstanding:
        return Holding.OUTSTANDING, available.outstanding[document]
    return Holding.TO_REQUEST, available.insufficient.get(document, "")


__all__ = [
    "NEEDS",
    "TREATMENT_LABELS",
    "Assessment",
    "Availability",
    "Holding",
    "Need",
    "Planned",
    "Population",
    "Treatment",
    "as_json",
    "assess",
    "availability",
    "higher",
    "holding",
    "plan",
    "weigh",
]
