"""Whether the documents are about the period the case is auditing at all.

The period is the case's (working rule 2): facts about the file come from the
case, not from a document that may be absent. That makes the case period the
one fact every period check stands on, and a case whose period was typed wrong
makes all of them wrong at once and in a way that looks like findings - the
statement reads as hundreds of days short, every line reads as mis-dated, and
a question opens about the "audit week" the documents never mention.

So the case period is put against the dates the documents themselves carry.
Where some document overlaps it, nothing here has anything to say: a statement
five days short is the bank's own period check's business. Where none does,
the checks that judge dates against the period say so and decline, naming
both periods, because judging a document against a period it was never about
is measuring nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..investigation.enums import DatasetKind
from .registry import RuleContext

#: How each dated document is named in a sentence.
_NAMES: dict[DatasetKind, str] = {
    DatasetKind.BANK_STATEMENT: "the bank statement",
    DatasetKind.SALES_REGISTER: "the sales register",
    DatasetKind.PURCHASE_REGISTER: "the purchase register",
    DatasetKind.TAXPAYER_IMPORTS: "the imports listing",
    DatasetKind.TAXPAYER_EXPORTS: "the exports listing",
    DatasetKind.EXEMPT_PURCHASES: "the exempt purchases listing",
    DatasetKind.REVERSE_CHARGE_PURCHASES: "the reverse-charge purchases listing",
    DatasetKind.CUSTOMS_IMPORT: "the import declarations",
    DatasetKind.CUSTOMS_EXPORT: "the export declarations",
    DatasetKind.VAT_RETURN: "the VAT return",
}


@dataclass(frozen=True, slots=True)
class Span:
    """The dates one document's own contents run between."""

    kind: DatasetKind
    first: date
    last: date

    @property
    def name(self) -> str:
        return _NAMES.get(self.kind, self.kind.value.replace("_", " ").lower())

    def overlaps(self, start: date, end: date) -> bool:
        return not (self.last < start or self.first > end)

    def describe(self) -> str:
        return f"{self.name} {self.first.isoformat()} to {self.last.isoformat()}"


def spans(ctx: RuleContext) -> list[Span]:
    """Every document on the case that carries dates, and the span they run over."""
    found: list[Span] = []
    for kind in ctx.datasets:
        dates: list[date] = []
        if kind is DatasetKind.BANK_STATEMENT and (bank := ctx.bank()) is not None:
            dates = [line.transaction_date for line in bank.lines if line.transaction_date]
        elif kind is DatasetKind.VAT_RETURN and (filed := ctx.vat_return()) is not None:
            dates = [day for day in (filed.period_from, filed.period_to) if day]
        elif kind in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT):
            customs = ctx.customs(kind)
            dates = (
                [line.declaration_date for line in customs.lines if line.declaration_date] if customs else []
            )
        elif (register := ctx.register(kind)) is not None:
            dates = [row.invoice_date for row in register.rows if row.invoice_date]
        if dates:
            found.append(Span(kind, min(dates), max(dates)))
    return sorted(found, key=lambda span: span.kind.value)


def outside(ctx: RuleContext) -> str:
    """Why the case period cannot be the documents' period, or nothing.

    Said only where no dated document overlaps the case period at all. One
    document inside it is enough to make the period a real one, and the gaps
    of the others are their own checks' to report.
    """
    start, end = ctx.period_from, ctx.period_to
    if start is None or end is None:
        return ""
    found = spans(ctx)
    if not found or any(span.overlaps(start, end) for span in found):
        return ""
    covered = "; ".join(span.describe() for span in found)
    return (
        f"None of the documents falls inside the period the case is auditing, {start.isoformat()} "
        f"to {end.isoformat()}: they cover {covered}. Either the case period or the documents are "
        "wrong, and nothing can be judged against the period until that is settled."
    )


def dated_outside(ctx: RuleContext, rows) -> list:
    """The lines dated outside the case period, or none where that cannot be said.

    None where the case states no period, and none where no document on the case
    falls in the period it states - judged against a period the file was never
    about, every line is "outside" it and the answer is about the case, not the
    lines (see :func:`outside`).
    """
    if ctx.period_from is None or ctx.period_to is None or outside(ctx):
        return []
    return [
        row
        for row in rows
        if row.invoice_date is not None and not (ctx.period_from <= row.invoice_date <= ctx.period_to)
    ]


def left_out_by_the_return(ctx: RuleContext, *, declared, whole, outside_the_period) -> bool:
    """Whether a return's figure is the register's less the lines dated outside the period.

    The one test, asked by every check that sets a register beside a return.
    A register exported for more than the period carries lines the return for
    the period never included, and the figures show it: the return disagrees
    with the register as a whole and agrees, to the aggregate tolerance, with
    the register less those lines. Both halves are needed. A return that agrees
    with the whole register carried them, and saying it left them out would
    explain away the tax on them; one that agrees with neither is a difference
    these lines do not account for.

    Whether those lines belong on an earlier return, a later one or none is the
    period check's question, and this does not answer it. What it settles is
    that the return under audit does not carry them - so no tax on them moves in
    this period, and a comparison of the two is not a difference.
    """
    if declared is None or not outside_the_period:
        return False
    if ctx.tolerance.within_aggregate(declared - whole):
        return False
    return ctx.tolerance.within_aggregate(declared - (whole - outside_the_period))
