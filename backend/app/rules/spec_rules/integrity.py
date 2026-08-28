"""Sequence, duplicates, credit notes and cut-off - SEQ-*, DUP-*, CN-*, CUT-*.

These do not check whether a line is arithmetically right. They check whether
the population behaves the way a real set of invoices behaves: numbers running
unbroken, each one issued once, every credit note attached to something it
reduces, and every supply landing in the period it belongs to.

The failure they exist to catch is the one arithmetic cannot see. An invoice
that was never recorded is perfectly consistent with every other line in the
file; the only trace it leaves is a gap in the series.
"""

from __future__ import annotations

import re
from collections import defaultdict

from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..registry import RegisterView, RowView, RuleContext
from ..rulebook import SpecRule, implements
from .support import described, money_or_zero

#: An invoice number as a series prefix and a running number. A register mixes
#: series - branches, document types, years - and comparing across them would
#: report a gap between every one.
_SERIES = re.compile(r"^(?P<prefix>.*?)(?P<number>\d+)\s*$")


@implements("SEQ-001")
def seq_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Within each invoice series, the numbers run unbroken."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    for prefix, numbers in _series(view).items():
        ordered = sorted(numbers)
        if len(ordered) < 2:
            continue
        evaluated += len(ordered)
        for gap in _gaps(ordered):
            missing = gap[-1] - gap[0] + 1
            label = f"{prefix}{gap[0]}" if missing == 1 else f"{prefix}{gap[0]} to {prefix}{gap[-1]}"
            found.append(
                Failure(
                    description=(
                        f"{missing} invoice number(s) absent from the '{prefix or 'unprefixed'}' "
                        f"series: {label}."
                    ),
                    evidence_ref=label,
                    detail=described(
                        [("series", prefix or "unprefixed"), ("missing", missing), ("range", label)]
                    ),
                )
            )
    return failures(found, evaluated)


@implements("SEQ-002")
def seq_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No unexplained reset or reuse of a lower number later in the period.

    A series that returns to a number it has already passed is either a second
    series sharing a prefix or a document written after the fact. Both are worth
    an auditor's attention and neither shows up as a gap.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    by_series: dict[str, list[tuple[int, RowView]]] = defaultdict(list)
    for row in view.rows:
        parsed = _parse_reference(row.invoice_number)
        if parsed is None or row.invoice_date is None:
            continue
        prefix, number = parsed
        by_series[prefix].append((number, row))

    for prefix, entries in by_series.items():
        in_date_order = sorted(entries, key=lambda item: (item[1].invoice_date, item[0]))
        evaluated += len(in_date_order)
        highest = None
        for number, row in in_date_order:
            if highest is not None and number < highest:
                found.append(
                    Failure(
                        description=(
                            f"Invoice {row.reference} dated {row.invoice_date.isoformat()} carries "
                            f"number {number}, below {highest} already used earlier in the series."
                        ),
                        evidence_ref=row.reference,
                        amount_sar=row.total_incl_vat,
                        detail=described(
                            [
                                ("series", prefix or "unprefixed"),
                                ("number", number),
                                ("highest so far", highest),
                            ]
                        ),
                        row_id=row.row_id,
                    )
                )
            else:
                highest = number
    return failures(found, evaluated)


@implements("SEQ-003")
def seq_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Invoice numbers run broadly in step with their dates.

    An inversion - a later number carrying an earlier date - is the signature of
    back-dating. Counted per series, because two branches numbering
    independently invert against each other constantly and mean nothing by it.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    by_series: dict[str, list[tuple[int, RowView]]] = defaultdict(list)
    for row in view.rows:
        parsed = _parse_reference(row.invoice_number)
        if parsed is None or row.invoice_date is None:
            continue
        by_series[parsed[0]].append((parsed[1], row))

    for prefix, entries in by_series.items():
        in_number_order = sorted(entries, key=lambda item: item[0])
        evaluated += len(in_number_order)
        latest = None
        for _, row in in_number_order:
            if latest is not None and row.invoice_date < latest:
                found.append(
                    Failure(
                        description=(
                            f"Invoice {row.reference} is dated {row.invoice_date.isoformat()}, "
                            f"earlier than {latest.isoformat()} on a lower number in the same series."
                        ),
                        evidence_ref=row.reference,
                        amount_sar=row.total_incl_vat,
                        detail=described(
                            [
                                ("series", prefix or "unprefixed"),
                                ("date", row.invoice_date),
                                ("previous date", latest),
                            ]
                        ),
                        row_id=row.row_id,
                    )
                )
            else:
                latest = row.invoice_date
    return failures(found, evaluated)


@implements("DUP-001")
def dup_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """An invoice number appears once."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")
    return _duplicate_check(view, _sales_key, "sales invoice")


@implements("DUP-002")
def dup_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A supplier invoice appears once.

    Keyed on the supplier, the number, the date and the gross amount together.
    Two suppliers legitimately use the same invoice number, and keying on the
    number alone would report every such pair as a duplicated claim.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")
    return _duplicate_check(view, _purchase_key, "supplier invoice")


@implements("DUP-004")
def dup_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A credit note appears once.

    A note recorded twice reduces output VAT twice, which is the same money
    lost as a duplicated purchase claim and harder to see - the second copy
    reconciles against the original invoice exactly as the first one does.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    notes = [row for row in view.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    seen: dict[tuple, list[RowView]] = defaultdict(list)
    for row in notes:
        seen[(row.invoice_number, row.original_invoice_number)].append(row)

    found = [
        Failure(
            description=(
                f"Credit note {rows[0].reference} against {rows[0].original_invoice_number} "
                f"appears {len(rows)} times."
            ),
            evidence_ref=rows[0].reference,
            amount_sar=money_or_zero(rows[0].vat_charged) * (len(rows) - 1),
            detail=described([("occurrences", len(rows)), ("against", rows[0].original_invoice_number)]),
            row_id=rows[0].row_id,
        )
        for rows in seen.values()
        if len(rows) > 1
    ]
    return failures(found, len(notes))


@implements("CUT-002")
def cut_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The tax point is the earliest of the triggers, not the latest.

    A register carries the invoice date; payment and delivery dates live in
    systems this file does not include. What can be checked here is that the
    date used is not later than the period the file claims to cover - the shape
    a deferred tax point takes.
    """
    if ctx.period_to is None:
        return not_run(
            "The period under audit is not known from the attached documents, so a deferred "
            "tax point cannot be identified."
        )

    found = []
    evaluated = 0
    from .support import registers

    for document, view in registers(ctx, rule):
        label = "sales" if document.value.startswith("SALES") else "purchase"
        for row in view.rows:
            if row.invoice_date is None:
                continue
            evaluated += 1
            if row.invoice_date <= ctx.period_to:
                continue
            found.append(
                Failure(
                    description=(
                        f"{label.capitalize()} line {row.reference} is dated "
                        f"{row.invoice_date.isoformat()}, after the period end "
                        f"{ctx.period_to.isoformat()}."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=row.total_incl_vat,
                    detail=described([("date", row.invoice_date), ("period end", ctx.period_to)]),
                    row_id=row.row_id,
                )
            )
    return failures(found, evaluated)


@implements("CUT-005")
def cut_005(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Input VAT is deducted only on a valid tax invoice.

    Goods received and not yet invoiced are accrued in the ledger, and the VAT
    on them is not deductible until the invoice exists. The shape on a register
    is a purchase carrying input VAT with no invoice number against it.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        claimed = money_or_zero(row.vat_charged)
        if claimed == 0:
            continue
        evaluated += 1
        if row.invoice_number:
            continue
        found.append(
            Failure(
                description=(
                    f"A purchase of {row.amount_excl_vat} claims {claimed} of input VAT with no "
                    "supplier invoice number recorded against it."
                ),
                evidence_ref=row.reference,
                amount_sar=claimed,
                detail=described(
                    [
                        ("input vat", claimed),
                        ("supplier", row.counterparty_name),
                        ("net", row.amount_excl_vat),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


# --------------------------------------------------------------------- helpers
def _parse_reference(reference: str | None) -> tuple[str, int] | None:
    """A reference split into its series prefix and its number."""
    if not reference:
        return None
    match = _SERIES.match(str(reference).strip())
    if match is None:
        return None
    return match.group("prefix"), int(match.group("number"))


def _series(view: RegisterView) -> dict[str, set[int]]:
    """The numbers present in each series."""
    found: dict[str, set[int]] = defaultdict(set)
    for row in view.rows:
        parsed = _parse_reference(row.invoice_number)
        if parsed is not None:
            found[parsed[0]].add(parsed[1])
    return found


def _gaps(ordered: list[int]) -> list[list[int]]:
    """Runs of absent numbers between the ones present."""
    runs = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if current - previous > 1:
            runs.append(list(range(previous + 1, current)))
    return runs


def _sales_key(row: RowView) -> tuple:
    return (row.invoice_number,)


def _purchase_key(row: RowView) -> tuple:
    return (
        row.counterparty_tax_id or row.counterparty_name,
        row.invoice_number,
        row.invoice_date,
        row.total_incl_vat,
    )


def _duplicate_check(view: RegisterView, key, label: str) -> Outcome:
    seen: dict[tuple, list[RowView]] = defaultdict(list)
    for row in view.rows:
        if not row.invoice_number:
            continue
        seen[key(row)].append(row)

    found = []
    for rows in seen.values():
        if len(rows) < 2:
            continue
        duplicated = money_or_zero(rows[0].total_incl_vat) * (len(rows) - 1)
        found.append(
            Failure(
                description=(
                    f"{label.capitalize()} {rows[0].reference} appears {len(rows)} times "
                    f"(rows {', '.join(str(r.row_number) for r in rows)})."
                ),
                evidence_ref=rows[0].reference,
                amount_sar=duplicated if duplicated else None,
                detail=described(
                    [
                        ("occurrences", len(rows)),
                        ("counterparty", rows[0].counterparty_name),
                        ("duplicated value", duplicated),
                    ]
                ),
                row_id=rows[0].row_id,
            )
        )
    return failures(found, len(view.rows))
