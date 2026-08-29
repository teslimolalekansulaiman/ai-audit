"""VAT return rules: structure, arithmetic, totals and the VAT computation."""

from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, expected_vat, quantise
from ..domain.vat_return import (
    BOXES_BY_KEY,
    CORRECTION_LIMIT,
    INPUT_VAT_BOXES,
    OUTPUT_VAT_BOXES,
    TOTAL_COMPONENTS,
    VAT_BOXES,
)
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

RETURN = frozenset({DatasetKind.VAT_RETURN})


def _spec(code: str, name: str, severity: Severity, checked: str, **kw) -> RuleSpec:
    return RuleSpec(code, name, RuleCategory.VAT_RETURN, RETURN, severity, checked, **kw)


@rule(
    _spec(
        "VR-STR-001",
        "Required VAT return boxes are present",
        Severity.HIGH,
        "Every box in the return schema was found in the uploaded workbook.",
    )
)
def required_boxes(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    missing = [
        box for box in VAT_BOXES if box.key not in vat_return.amounts and box.key not in vat_return.vats
    ]
    if not missing:
        return passed(f"All {len(VAT_BOXES)} boxes present.", evaluated=len(VAT_BOXES))
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        summary=f"{len(missing)} box(es) could not be read from the return.",
        records_evaluated=len(VAT_BOXES),
        exceptions=[
            ExceptionRecord(
                reference=f"Box {box.code}",
                computed={"box": box.label, "status": "not found"},
                dataset_id=vat_return.dataset_id,
            )
            for box in missing
        ],
    )


@rule(
    _spec(
        "VR-STR-002",
        "No unexpected negative box values",
        Severity.MEDIUM,
        "Sales and purchase boxes are not negative; only corrections and net VAT may be.",
    )
)
def no_negative_boxes(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    allowed_negative = {
        "previous_period_corrections",
        "net_vat_due",
        "total_vat_due",
        "credit_carried_forward",
    }
    exceptions = []
    checked = 0
    for key, value in vat_return.amounts.items():
        if value is None or key in allowed_negative:
            continue
        checked += 1
        if value < 0:
            exceptions.append(
                ExceptionRecord(
                    reference=f"Box {BOXES_BY_KEY[key].code}",
                    computed={"box": BOXES_BY_KEY[key].label, "value": str(value)},
                    amount=value,
                    dataset_id=vat_return.dataset_id,
                )
            )
    if not exceptions:
        return passed("No unexpected negative values.", evaluated=checked)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} box(es) carry a negative value.",
        records_evaluated=checked,
        exceptions=exceptions,
    )


def _rate_check(ctx: RuleContext, key: str, code_label: str) -> RuleOutcome:
    vat_return = ctx.vat_return()
    amount, vat = vat_return.amount(key), vat_return.vat(key)
    if amount is None or vat is None:
        return not_run(f"{code_label} amount or VAT is not present in the return.")
    expected = expected_vat(amount, ctx.standard_rate)
    difference = quantise(vat - expected)
    metrics = {
        "declared_amount": str(amount),
        "declared_vat": str(vat),
        "expected_vat": str(expected),
        "difference": str(difference),
        "rate": str(ctx.standard_rate),
        "tolerance": str(ctx.tolerance.aggregate),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed(
            f"{code_label} VAT agrees with the amount at {ctx.standard_rate:%}.", evaluated=1, **metrics
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{code_label}: declared VAT differs from amount x {ctx.standard_rate:%} by SAR {abs(difference):,}.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                reference=code_label,
                computed=metrics,
                amount=difference,
                vat_impact=difference,
                dataset_id=vat_return.dataset_id,
            )
        ],
        # The amount in question is the difference, not the whole box.
        amount_affected=difference,
        vat_impact=difference,
        metrics=metrics,
    )


@rule(
    _spec(
        "VR-CAL-001",
        "Standard rated sales VAT equals amount x rate",
        Severity.CRITICAL,
        "Box 1 VAT reconciles to box 1 amount at the standard rate.",
        evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.ADJUSTMENT_SCHEDULE),
        regulatory_tags=("output vat", "tax rate"),
    )
)
def standard_sales_vat(ctx: RuleContext) -> RuleOutcome:
    return _rate_check(ctx, "standard_rated_sales", "Standard rated sales")


@rule(
    _spec(
        "VR-CAL-002",
        "Standard rated purchases VAT equals amount x rate",
        Severity.HIGH,
        "Box 7 VAT reconciles to box 7 amount at the standard rate.",
        evidence_hints=(DocumentKind.PURCHASE_INVOICE,),
        regulatory_tags=("input vat", "tax rate"),
    )
)
def standard_purchase_vat(ctx: RuleContext) -> RuleOutcome:
    return _rate_check(ctx, "standard_rated_purchases", "Standard rated purchases")


def _total_check(ctx: RuleContext, total_key: str) -> RuleOutcome:
    vat_return = ctx.vat_return()
    components = TOTAL_COMPONENTS[total_key]
    declared = vat_return.amount(total_key)
    if declared is None:
        return not_run(f"{BOXES_BY_KEY[total_key].label} is not present in the return.")
    parts = {key: vat_return.amount(key) for key in components}
    computed = quantise(sum((v for v in parts.values() if v is not None), start=Decimal(0)))
    difference = quantise(declared - computed)
    metrics = {
        "declared": str(declared),
        "sum_of_components": str(computed),
        "difference": str(difference),
        "tolerance": str(ctx.tolerance.aggregate),
        **{f"box_{k}": str(v) for k, v in parts.items()},
    }
    label = BOXES_BY_KEY[total_key].label
    if ctx.tolerance.within_aggregate(difference):
        return passed(f"{label} equals the sum of its components.", evaluated=len(components), **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{label} differs from the sum of its components by SAR {abs(difference):,}.",
        records_evaluated=len(components),
        exceptions=[
            ExceptionRecord(
                reference=label, computed=metrics, amount=difference, dataset_id=vat_return.dataset_id
            )
        ],
        amount_affected=difference,
        metrics=metrics,
    )


@rule(
    _spec(
        "VR-TOT-001",
        "Total sales equals the sum of its components",
        Severity.HIGH,
        "Box 6 equals boxes 1 to 5.",
    )
)
def total_sales(ctx: RuleContext) -> RuleOutcome:
    return _total_check(ctx, "total_sales")


@rule(
    _spec(
        "VR-TOT-002",
        "Total purchases equals the sum of its components",
        Severity.HIGH,
        "Box 12 equals boxes 7 to 11.",
    )
)
def total_purchases(ctx: RuleContext) -> RuleOutcome:
    return _total_check(ctx, "total_purchases")


@rule(
    _spec(
        "VR-CAL-003",
        "Total VAT due equals output VAT less input VAT",
        Severity.CRITICAL,
        "Box 13 reconciles to the VAT reported in the sales and purchase boxes.",
    )
)
def total_vat_due(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    declared = vat_return.vat("total_vat_due")
    if declared is None:
        return not_run("Total VAT due is not present in the return.")
    output = quantise(sum((vat_return.vat(k) or ZERO for k in OUTPUT_VAT_BOXES), start=Decimal(0)))
    deductible = quantise(sum((vat_return.vat(k) or ZERO for k in INPUT_VAT_BOXES), start=Decimal(0)))
    # Reverse-charge VAT is both output and input, so it nets to nil on box 13.
    reverse_charge = vat_return.vat("imports_reverse_charge") or ZERO
    computed = quantise(output + reverse_charge - deductible)
    difference = quantise(declared - computed)
    metrics = {
        "declared": str(declared),
        "output_vat": str(output),
        "input_vat": str(deductible),
        "reverse_charge_vat": str(reverse_charge),
        "computed": str(computed),
        "difference": str(difference),
        "tolerance": str(ctx.tolerance.aggregate),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed("Total VAT due reconciles to the declared boxes.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Total VAT due differs from output less input VAT by SAR {abs(difference):,}.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Total VAT due",
                metrics,
                amount=difference,
                vat_impact=difference,
                dataset_id=vat_return.dataset_id,
            )
        ],
        vat_impact=difference,
        metrics=metrics,
    )


@rule(
    _spec(
        "VR-CAL-004",
        "Net VAT reconciles to total VAT, corrections and credit",
        Severity.HIGH,
        "Box 16 equals box 13 plus box 14 less box 15.",
    )
)
def net_vat(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    declared = vat_return.vat("net_vat_due")
    total_due = vat_return.vat("total_vat_due")
    if declared is None or total_due is None:
        return not_run("Net VAT due or total VAT due is not present in the return.")
    correction = vat_return.vat("previous_period_corrections") or ZERO
    credit = vat_return.vat("credit_carried_forward") or ZERO
    computed = quantise(total_due + correction - credit)
    difference = quantise(declared - computed)
    metrics = {
        "declared": str(declared),
        "total_vat_due": str(total_due),
        "corrections": str(correction),
        "credit_carried_forward": str(credit),
        "computed": str(computed),
        "difference": str(difference),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed("Net VAT reconciles.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Net VAT differs from the computed figure by SAR {abs(difference):,}.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Net VAT due",
                metrics,
                amount=difference,
                vat_impact=difference,
                dataset_id=vat_return.dataset_id,
            )
        ],
        vat_impact=difference,
        metrics=metrics,
    )


@rule(
    _spec(
        "VR-ADJ-001",
        "Previous-period correction within the permitted limit",
        Severity.HIGH,
        f"Box 14 does not exceed SAR {Decimal(CORRECTION_LIMIT):,}, above which an amended return is "
        "generally required.",
        evidence_hints=(DocumentKind.ADJUSTMENT_SCHEDULE, DocumentKind.PREVIOUS_VAT_RETURN),
        regulatory_tags=("correction", "amended return"),
    )
)
def correction_limit(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    correction = vat_return.vat("previous_period_corrections")
    if correction is None:
        return not_run("Previous-period corrections box is not present in the return.")
    limit = Decimal(CORRECTION_LIMIT)
    metrics = {"correction": str(correction), "limit": str(limit)}
    if abs(correction) <= limit:
        return passed("Correction is within the permitted limit.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Previous-period correction of SAR {abs(correction):,} exceeds the SAR {limit:,} limit.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Corrections from previous period",
                metrics,
                amount=correction,
                vat_impact=correction,
                dataset_id=vat_return.dataset_id,
            )
        ],
        amount_affected=correction,
        vat_impact=correction,
        metrics=metrics,
    )
