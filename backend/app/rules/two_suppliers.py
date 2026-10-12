"""The same amount, billed by two suppliers.

A duplicate claim is usually looked for within one supplier - the same invoice
twice, or the same amount twice under two numbers. A project company's register
held something none of that could see: two contractors each billing three
milestones of identical value, on the same days, 9,641,250 of input tax a
supplier. If the milestones are one piece of work, the tax on one set is
claimed twice; if they are two contracts that happen to be priced alike, there
is nothing to see.

Which it is cannot be read off the figures, and it must not be read off the
words either: two descriptions saying "Milestone M4" may describe the same work
or two jobs with the same stage name, and deciding that is a judgement about
meaning (CLAUDE.md, rule 1). So this check finds the structure and stops - the
same amount and tax, the same currency where one is stated, different
suppliers, dates close together, an amount worth asking about - and states what
is at stake if the lines turn out to be one piece of work. The contracts and the
payment trail settle it, and the auditor records which it was.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from ..domain.exchange import currency_code
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RowView, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

#: How far apart two lines may be dated and still read as one billing. A
#: milestone invoiced to two parties in the same month is the pattern; the same
#: amount a year apart is a recurring charge, which this does not ask about.
WINDOW = timedelta(days=31)


def _supplier(row: RowView) -> str | None:
    named = (row.counterparty_tax_id or "").strip() or (row.counterparty_name or "").strip().casefold()
    return named or None


def _named(row: RowView) -> str:
    return f"{row.counterparty_name or _supplier(row)} {row.reference}"


def _clusters(rows: list[RowView]) -> list[list[RowView]]:
    """Lines of one amount, split wherever the gap between dates exceeds the window."""
    ordered = sorted(rows, key=lambda row: row.invoice_date)
    clusters: list[list[RowView]] = [[ordered[0]]]
    for row in ordered[1:]:
        if row.invoice_date - clusters[-1][-1].invoice_date <= WINDOW:
            clusters[-1].append(row)
        else:
            clusters.append([row])
    return clusters


@rule(
    RuleSpec(
        "PR-XSP-001",
        "The same amount billed by two suppliers",
        RuleCategory.PURCHASE,
        frozenset({DatasetKind.PURCHASE_REGISTER}),
        Severity.HIGH,
        "Purchase lines of identical amount and tax - in the same currency where one is stated - "
        "billed by different suppliers within a month of each other, above the case's materiality. "
        "Whether the lines describe the same work is not decided here.",
        evidence_hints=(),
    )
)
def same_amount_two_suppliers(ctx: RuleContext) -> RuleOutcome:
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register is attached to this case.")
    usable = [
        row
        for row in view.rows
        if row.amount_excl_vat is not None
        and row.vat_charged is not None
        and row.invoice_date is not None
        and _supplier(row) is not None
        and not row.is_credit_note
        and ctx.materiality.is_material(row.amount_excl_vat)
    ]
    if not usable:
        return not_run(
            "No purchase line above the case's materiality states an amount, its tax, a date and a "
            "supplier together, so no two suppliers can be put side by side."
        )

    by_amount: dict[tuple, list[RowView]] = defaultdict(list)
    for row in usable:
        by_amount[(row.amount_excl_vat, row.vat_charged, currency_code(row.invoice_currency))].append(row)

    exceptions = []
    at_stake = ZERO
    for (amount, vat, currency), rows in sorted(by_amount.items(), key=lambda item: -item[0][0]):
        if len({_supplier(row) for row in rows}) < 2:
            continue
        for cluster in _clusters(rows):
            suppliers = sorted({_supplier(row) for row in cluster})
            if len(suppliers) < 2:
                continue
            repeated = quantise(vat * (len(suppliers) - 1))
            at_stake += repeated
            named = " / ".join(_named(row) for row in cluster)
            exceptions.append(
                ExceptionRecord(
                    reference=named,
                    computed={
                        "amount": str(amount),
                        "vat_each": str(vat),
                        "currency": currency or "",
                        "suppliers": str(len(suppliers)),
                        # Each line by name, invoice and row. The reference
                        # carried them only joined, and is cut at a length a
                        # cluster of three long names runs past.
                        "lines": " | ".join(
                            f"{_named(row)}, row {row.row_number}, {row.invoice_date}" for row in cluster
                        ),
                        "dates": ", ".join(str(row.invoice_date) for row in cluster),
                        "as_described": " | ".join((row.description or "").strip() for row in cluster),
                        "vat_if_one_piece_of_work": str(repeated),
                    },
                    amount=amount,
                    row_id=cluster[0].row_id,
                    # Every invoice of the amount, so the screen draws them
                    # together. Shown one at a time, three findings of one
                    # amount each read as three unrelated invoices of three
                    # different amounts.
                    with_rows=tuple(row.row_id for row in cluster[1:]),
                    dataset_id=view.dataset_id,
                )
            )

    scope = {"lines_compared": str(len(usable)), "window_days": str(WINDOW.days)}
    if not exceptions:
        return passed(
            f"No amount among {len(usable)} material purchase line(s) was billed by two suppliers "
            f"within {WINDOW.days} days of each other.",
            evaluated=len(usable),
            **scope,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(exceptions)} amount(s) billed by more than one supplier within {WINDOW.days} days, "
        f"SAR {at_stake:,} of input tax if each describes one piece of work. Whether it does is not "
        "established here; the contracts and the payment trail settle it.",
        records_evaluated=len(usable),
        exceptions=exceptions,
        conditional_vat=at_stake,
        metrics={**scope, "vat_if_one_piece_of_work": str(at_stake)},
        unit="amount",
    )
