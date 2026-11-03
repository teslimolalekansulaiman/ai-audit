"""Analytical review: ratios and concentrations that give context to exceptions."""

from decimal import Decimal

from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule


@rule(
    RuleSpec(
        "AN-RAT-001",
        "Output VAT as a share of sales, against the standard rate",
        RuleCategory.ANALYTICAL,
        frozenset({DatasetKind.VAT_RETURN}),
        Severity.INFO,
        "Output VAT as a share of total sales, compared with the standard rate. A materially "
        "lower rate is expected where zero-rated or exempt supplies exist.",
    )
)
def effective_output_rate(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    sales = vat_return.amount("total_sales")
    output = vat_return.vat("standard_rated_sales")
    if not sales or output is None:
        return not_run("Total sales or output VAT is not present in the return.")
    effective = (output / sales) if sales else Decimal(0)
    return passed(
        f"Effective output VAT rate is {effective:.2%} against a standard rate of {ctx.standard_rate:.2%}.",
        evaluated=1,
        effective_rate=f"{effective:.4%}",
        standard_rate=f"{ctx.standard_rate:.2%}",
        total_sales=str(sales),
        output_vat=str(output),
    )


@rule(
    RuleSpec(
        "AN-RAT-002",
        "Purchases as a share of sales, against the sector",
        RuleCategory.ANALYTICAL,
        frozenset({DatasetKind.VAT_RETURN}),
        Severity.INFO,
        "Total purchases against total sales, as a sense check on margin.",
    )
)
def purchase_ratio(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    sales, purchases = vat_return.amount("total_sales"), vat_return.amount("total_purchases")
    if not sales or purchases is None:
        return not_run("Total sales or total purchases is not present in the return.")
    ratio = (purchases / sales) if sales else Decimal(0)
    return passed(
        f"Purchases are {ratio:.1%} of sales.",
        evaluated=1,
        ratio=f"{ratio:.2%}",
        total_sales=str(sales),
        total_purchases=str(purchases),
    )


@rule(
    RuleSpec(
        "AN-ZRO-001",
        "How much of the zero-VAT sales sits with one customer",
        RuleCategory.ANALYTICAL,
        frozenset({DatasetKind.SALES_REGISTER}),
        Severity.MEDIUM,
        "Share of sales value carrying no VAT. A high share is not itself an error, but it "
        "raises the value at stake in the tax-treatment question.",
    )
)
def zero_vat_concentration(ctx: RuleContext) -> RuleOutcome:
    register = ctx.register(DatasetKind.SALES_REGISTER)
    if not register.rows:
        return not_run("The sales register contains no rows.")
    zero_value = quantise(
        sum(
            (
                r.amount_excl_vat or ZERO
                for r in register.rows
                if r.vat_charged is not None and r.vat_charged == 0
            ),
            start=Decimal(0),
        )
    )
    grand = register.total_amount or Decimal(0)
    share = (zero_value / grand) if grand else Decimal(0)
    metrics = {"zero_vat_value": str(zero_value), "total_value": str(grand), "share": f"{share:.2%}"}
    if share < Decimal("0.02"):
        return passed(f"Zero-VAT sales are {share:.1%} of value.", evaluated=len(register.rows), **metrics)
    return RuleOutcome(
        RuleStatus.WARNING,
        f"Zero-VAT sales are {share:.1%} of value (SAR {zero_value:,}), pending treatment validation.",
        records_evaluated=len(register.rows),
        exceptions=[
            ExceptionRecord(
                "Zero-VAT concentration", metrics, amount=zero_value, dataset_id=register.dataset_id
            )
        ],
        amount_affected=zero_value,
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "AN-REF-001",
        "Whether the period claims a refund rather than paying tax",
        RuleCategory.ANALYTICAL,
        frozenset({DatasetKind.VAT_RETURN}),
        Severity.MEDIUM,
        "Whether the period is a net refund, which warrants closer review of input VAT.",
    )
)
def refund_position(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    net = vat_return.vat("net_vat_due")
    if net is None:
        return not_run("Net VAT due is not present in the return.")
    if net >= 0:
        return passed(f"Net VAT payable of SAR {net:,}.", evaluated=1, net_vat=str(net), position="PAYABLE")
    return RuleOutcome(
        RuleStatus.WARNING,
        f"The period is a net refund of SAR {abs(net):,}.",
        records_evaluated=1,
        exceptions=[ExceptionRecord("Net VAT due", {"net_vat": str(net), "position": "REFUND"}, amount=net)],
        # The credit claimed, as the amount the review is about. Its VAT is the
        # return's own net figure, kept for the screen that states it, and the
        # issue this raises reports no VAT impact of its own.
        amount_affected=abs(net),
        vat_impact=net,
        metrics={"net_vat": str(net), "position": "REFUND"},
    )
