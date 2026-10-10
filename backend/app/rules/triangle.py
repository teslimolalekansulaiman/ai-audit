"""Three sources for one side of the return, and the three comparisons between them.

A two-way reconciliation says the numbers differ. It cannot say which of them is
wrong, because with two figures and one difference there is nothing to break the
tie. Three independent sources can:

    the register        what the taxpayer's own books say
    the return          what was declared to the authority
    the e-invoices      what the authority itself holds

and the three edges between them each mean something different:

    register vs return      the books are right and the return was prepared
                            wrongly - a preparation error, not a trading one
    register vs e-invoices  invoices cleared but never booked, or booked but
                            never cleared - a completeness question
    e-invoices vs return    declared against the authority's own record, which
                            is the strongest of the three because one side of
                            it is not the taxpayer's to state

The value is not three comparisons. It is that **when two agree and one
disagrees, the odd one out is where the error is**, and no pair of two-way
reconciliations produces that conclusion.

The third source is now read rather than declared absent. An invoice extract is
rows, and the totals are summed from them under the canonical names the
ingestion layer maps headers onto - so an extract whose columns are titled
differently still arrives here the same way, and one missing a column produces
nothing for that column rather than a zero. That distinction carries the whole
VAT leg: an extract with no VAT column has said nothing about VAT, and a zero
there would report the taxpayer's entire output tax as a discrepancy.

Two of the edges compare totals. The register against the invoices compares
something totals cannot: *which* transactions, one by one. Two populations can
agree to the riyal and describe different documents, so that leg carries a
line-level comparison as well - and where an invoice reference does not
identify a single line, it reports the candidates rather than pairing them off.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..domain.money import money, quantise
from ..investigation.enums import DatasetKind, ReconciliationKind, ReconciliationSide
from .registry import RegisterView, RuleContext
from .transactions import Comparison, Line, compare

#: A difference below which two sources agree. Rounding, not a discrepancy.
NOISE = Decimal("1.00")


class SourceKey(StrEnum):
    """Who is asserting the figure.

    Three of these were the whole vocabulary when the register against the
    return against the cleared invoices was the only three-cornered comparison
    the platform could draw. The rest arrived with the documents: a customs
    declaration, a trial balance and a bank statement each assert figures about
    the same period, and each closes a loop the first three could not.
    """

    #: Whichever register the side in question is about. Kept for the sales and
    #: purchase triangles, which are each about one of them.
    REGISTER = "REGISTER"
    RETURN = "RETURN"
    E_INVOICE = "E_INVOICE"
    SALES_REGISTER = "SALES_REGISTER"
    PURCHASE_REGISTER = "PURCHASE_REGISTER"
    CUSTOMS_IMPORT = "CUSTOMS_IMPORT"
    CUSTOMS_EXPORT = "CUSTOMS_EXPORT"
    #: The trial balance. Named for what it is rather than for the file, since
    #: a general ledger would assert the same figures.
    LEDGER = "LEDGER"
    BANK = "BANK"


SOURCE_LABELS: dict[SourceKey, str] = {
    SourceKey.REGISTER: "The taxpayer's register",
    SourceKey.RETURN: "The VAT return",
    SourceKey.E_INVOICE: "Cleared e-invoices",
    SourceKey.SALES_REGISTER: "The sales register",
    SourceKey.PURCHASE_REGISTER: "The purchase register",
    SourceKey.CUSTOMS_IMPORT: "The import declarations",
    SourceKey.CUSTOMS_EXPORT: "The export declarations",
    SourceKey.LEDGER: "The books",
    SourceKey.BANK: "The bank statement",
}

#: The three edges, in the order an auditor reads them: own books against the
#: declaration first, because that is the one every case can draw.
EDGES: tuple[tuple[SourceKey, SourceKey], ...] = (
    (SourceKey.REGISTER, SourceKey.RETURN),
    (SourceKey.REGISTER, SourceKey.E_INVOICE),
    (SourceKey.E_INVOICE, SourceKey.RETURN),
)

#: What a difference on each edge points at. Stated once, here, because it is
#: the whole reason for drawing three edges rather than one.
EDGE_MEANING: dict[tuple[SourceKey, SourceKey], str] = {
    (SourceKey.REGISTER, SourceKey.RETURN): (
        "The books and the declaration disagree, which points at how the return was prepared "
        "rather than at what was traded."
    ),
    (SourceKey.REGISTER, SourceKey.E_INVOICE): (
        "The books and the cleared invoices disagree, which points at completeness: invoices "
        "cleared but never booked, or booked and never cleared."
    ),
    (SourceKey.E_INVOICE, SourceKey.RETURN): (
        "The declaration disagrees with the authority's own record of what was cleared. The "
        "strongest of the three, because one side of it is not the taxpayer's to state."
    ),
}


@dataclass(frozen=True, slots=True)
class Source:
    """One assertion of a side's figures, and whether it is available at all."""

    key: SourceKey
    label: str
    net: Decimal | None = None
    vat: Decimal | None = None
    #: How many documents or lines stand behind it, where that is meaningful.
    lines: int = 0
    #: Empty when present. Otherwise why this source could not be read.
    absent: str = ""
    #: Empty unless the source is attached and still cannot be used - a trial
    #: balance nobody has classified, a register whose treatments are its own
    #: words. Distinct from absent because the auditor's next move is different:
    #: one is an upload to ask for, the other is never.
    unusable: str = ""

    @property
    def available(self) -> bool:
        return not self.absent and not self.unusable


@dataclass(frozen=True, slots=True)
class Leg:
    """One edge of the triangle, drawn or explicitly not drawn."""

    left: SourceKey
    right: SourceKey
    label: str
    meaning: str
    net_difference: Decimal | None = None
    vat_difference: Decimal | None = None
    #: Empty when the leg was drawn. Otherwise which source was missing.
    blocked: str = ""
    #: Empty unless both sources are here and the comparison still cannot be
    #: made. The third state, and the reason for it: an upload answers a blocked
    #: edge and answers nothing here, so an auditor who cannot tell them apart
    #: writes to the taxpayer for a document they already sent.
    held: str = ""
    #: The comparison this edge is, where it is one of the catalogue's. The
    #: sales and purchase triangles predate the catalogue and leave it unset.
    kind: ReconciliationKind | None = None
    #: Whether a difference on this edge is a question. False where the
    #: comparison behind it concluded that the direction the figures fell in is
    #: an ordinary one - a purchase register above the import declarations
    #: holds what was bought at home - so the edge is drawn as a figure and not
    #: as a difference somebody has to account for.
    question: bool = True

    @property
    def drawn(self) -> bool:
        return not self.blocked and not self.held

    @property
    def difference(self) -> Decimal | None:
        """The figure this edge turns on.

        The tax where the comparison measures tax, the consideration where it
        measures consideration. One number, because an edge carries one label
        and drawing two on it would say nothing either says.
        """
        return self.vat_difference if self.vat_difference is not None else self.net_difference

    @property
    def agrees(self) -> bool | None:
        """Whether the two sources agree, or None where the leg was not drawn."""
        if not self.drawn or self.difference is None:
            return None
        return abs(self.difference) < NOISE

    @property
    def differs(self) -> bool:
        """Whether this edge carries a difference somebody has to account for.

        Not the same as not agreeing. An edge whose comparison concluded that
        the direction it fell in is an ordinary one differs, and is not a
        question - and counted as one it made a triangle with two agreeing
        edges read as three sources that all disagree.
        """
        return self.agrees is False and self.question


@dataclass(frozen=True, slots=True)
class Triangle:
    """One side of the return, seen from every source that can speak to it."""

    side: ReconciliationSide
    label: str
    sources: tuple[Source, ...]
    legs: tuple[Leg, ...]
    #: Which of the side's loops this is. The border makes two - imports and
    #: exports - and they are separate pictures, not one picture drawn twice.
    key: str = ""
    #: The register against the invoices, transaction by transaction. Present
    #: only where both sources are, because a comparison needs two populations.
    lines: Comparison | None = None

    @property
    def complete(self) -> bool:
        return all(source.available for source in self.sources)

    def odd_one_out(self) -> SourceKey | None:
        """The source the other two disagree with, where the triangle is closed.

        The conclusion three sources buy that two cannot. Returns None where a
        leg is missing, where everything agrees, or where all three differ -
        the last being a real state, and one that means something is wrong with
        more than one of them.
        """
        drawn = [leg for leg in self.legs if leg.drawn]
        if len(drawn) != len(self.legs):
            return None

        disagreeing = [leg for leg in drawn if leg.differs]
        if len(disagreeing) != 2:
            return None

        # The odd source is the one both disagreeing edges touch.
        first, second = disagreeing
        shared = {first.left, first.right} & {second.left, second.right}
        return next(iter(shared)) if len(shared) == 1 else None

    def reading(self) -> str:
        """What the triangle establishes, in the auditor's terms.

        Written against whatever sources this particular loop has, because the
        loops differ: one of them is missing an e-invoice extract, another a
        customs register, and a third has every document it needs and a trial
        balance nobody has classified. Counting rather than asserting "two of
        the three" is what lets the same sentence serve all of them.
        """
        unusable = [source for source in self.sources if source.unusable]
        if unusable:
            names = ", ".join(in_a_sentence(source.label) for source in unusable)
            drawn = sum(1 for leg in self.legs if leg.drawn)
            return (
                f"Every source this needs is attached. {names[:1].upper()}{names[1:]} cannot be "
                f"read yet, so {drawn} of {len(self.legs)} comparisons could be drawn. No document "
                f"would change that."
            )

        missing = [source for source in self.sources if source.absent]
        if missing:
            names = ", ".join(in_a_sentence(source.label) for source in missing)
            here = len(self.sources) - len(missing)
            drawn = sum(1 for leg in self.legs if leg.drawn)
            return (
                f"{here} of the {len(self.sources)} sources {'is' if here == 1 else 'are'} "
                f"here; {names} "
                f"{'is' if len(missing) == 1 else 'are'} not, so {drawn} of {len(self.legs)} "
                f"comparisons could be drawn. What is drawn stands on its own - it simply cannot "
                f"say which of the two figures is the wrong one."
            )

        odd = self.odd_one_out()
        if odd is not None:
            return (
                f"{SOURCE_LABELS[odd]} disagrees with both of the others, which agree with each "
                f"other. That is what points at where the error is, and it is the conclusion no "
                f"pair of two-way comparisons can reach."
            )
        drawn = [leg for leg in self.legs if leg.drawn]
        if all(leg.agrees for leg in drawn):
            return "All three sources agree, which is the strongest clean result available here."
        differing = [leg for leg in drawn if leg.differs]
        if not differing:
            ordinary = sum(1 for leg in drawn if not leg.agrees)
            return (
                f"No pair of the three differs in a way that is a question: {len(drawn) - ordinary} "
                f"agree, and {ordinary} {'differs' if ordinary == 1 else 'differ'} only in the "
                f"direction that is not one, as stated under {'it' if ordinary == 1 else 'each'}."
            )
        if len(differing) == 1:
            # Two-way comparisons of different things need not be transitive,
            # so one pair can differ while the other two agree. That is one
            # question, not three sources at odds with each other.
            return (
                f"One pair differs - {in_a_sentence(differing[0].label)} - "
                "and the others do not. A difference between two sources cannot say which of "
                "them is wrong."
            )
        return (
            "All three sources differ from one another, so no single one of them can be treated "
            "as the reference. Each pair is a separate question."
        )


def triangle(ctx: RuleContext, side: ReconciliationSide) -> Triangle | None:
    """The three sources for one side, and every edge that can be drawn between them."""
    if side is ReconciliationSide.SALES:
        register = ctx.register(DatasetKind.SALES_REGISTER)
        invoices = ctx.datasets.get(DatasetKind.SALES_INVOICE)
        boxes = ("total_sales", "standard_rated_sales")
        label = "Sales"
    elif side is ReconciliationSide.PURCHASES:
        register = ctx.register(DatasetKind.PURCHASE_REGISTER)
        invoices = ctx.datasets.get(DatasetKind.PURCHASE_INVOICE)
        boxes = ("total_purchases", "standard_rated_purchases")
        label = "Purchases"
    else:
        return None

    sources = (
        _from_register(register, side),
        _from_return(ctx, boxes),
        _from_invoices(invoices, side),
    )
    by_key = {source.key: source for source in sources}
    return Triangle(
        side=side,
        key=side.value,
        label=label,
        sources=sources,
        legs=tuple(_leg(by_key[left], by_key[right]) for left, right in EDGES),
        lines=_line_by_line(register, invoices, label),
    )


def _line_by_line(register: RegisterView | None, invoices: object | None, label: str) -> Comparison | None:
    """The register against the invoices, one transaction at a time.

    Drawn only where both populations exist. A comparison against nothing would
    report every booked line as missing from the invoices, which is a statement
    about an absent file dressed up as a statement about the taxpayer.
    """
    if register is None or invoices is None:
        return None
    return compare(
        [
            Line(
                reference=row.invoice_number or "",
                amount=row.amount_excl_vat,
                vat=row.vat_charged,
                when=row.invoice_date,
                counterparty=row.counterparty_name or "",
                row_number=row.row_number,
            )
            for row in register.rows
        ],
        invoice_lines(invoices),
        left_label=f"the {label.lower()} register",
        right_label="the cleared invoices",
    )


def _from_register(view: RegisterView | None, side: ReconciliationSide) -> Source:
    name = "sales" if side is ReconciliationSide.SALES else "purchase"
    if view is None:
        return Source(
            key=SourceKey.REGISTER,
            label=SOURCE_LABELS[SourceKey.REGISTER],
            absent=f"No {name} register is attached to this case.",
        )
    return Source(
        key=SourceKey.REGISTER,
        label=SOURCE_LABELS[SourceKey.REGISTER],
        net=view.total_amount,
        vat=view.total_vat,
        lines=len(view.rows),
    )


def _from_return(ctx: RuleContext, boxes: tuple[str, str]) -> Source:
    vat_return = ctx.vat_return()
    if vat_return is None:
        return Source(
            key=SourceKey.RETURN,
            label=SOURCE_LABELS[SourceKey.RETURN],
            absent="No VAT return is attached to this case.",
        )
    net_box, vat_box = boxes
    return Source(
        key=SourceKey.RETURN,
        label=SOURCE_LABELS[SourceKey.RETURN],
        net=vat_return.amount(net_box),
        vat=vat_return.vat(vat_box),
    )


def _from_invoices(dataset: object | None, side: ReconciliationSide) -> Source:
    """The authority's own record of what was cleared, read from its lines.

    This used to report itself absent whatever was attached, because it asked
    the dataset for totals an evidence dataset does not carry. An invoice
    extract is rows, so the totals are summed from them - and a column the
    extract does not have stays None rather than zero. The distinction matters
    on the VAT leg: an extract with no VAT column has said nothing about VAT,
    and a zero there would read as a taxpayer who cleared none.
    """
    name = "sales" if side is ReconciliationSide.SALES else "purchase"
    if dataset is None:
        return Source(
            key=SourceKey.E_INVOICE,
            label=SOURCE_LABELS[SourceKey.E_INVOICE],
            absent=(
                f"No cleared {name} e-invoice extract is attached. Two of the three comparisons "
                f"on this side need it, and neither is reported as passing without it."
            ),
        )

    rows = list(invoice_lines(dataset))
    if not rows:
        return Source(
            key=SourceKey.E_INVOICE,
            label=SOURCE_LABELS[SourceKey.E_INVOICE],
            absent=(
                f"The attached {name} e-invoice extract carries no readable lines, so it can "
                f"stand against neither the register nor the return."
            ),
        )

    return Source(
        key=SourceKey.E_INVOICE,
        label=SOURCE_LABELS[SourceKey.E_INVOICE],
        net=_total(row.amount for row in rows),
        vat=_total(row.vat for row in rows),
        lines=len(rows),
    )


def _total(values: Iterable[Decimal | None]) -> Decimal | None:
    """A column's total, or None where the extract does not carry the column.

    Summing absent values to zero is the failure this exists to avoid: an
    extract with no VAT column would otherwise report zero VAT cleared, and the
    leg against the return would call the whole of the taxpayer's output tax a
    discrepancy.
    """
    present = [value for value in values if value is not None]
    return quantise(sum(present, start=Decimal(0))) if present else None


def invoice_lines(dataset: object | None) -> list[Line]:
    """An invoice extract as transactions, for comparing against a register.

    Reads the canonical names the ingestion layer maps headers onto, so an
    extract whose columns are titled differently still arrives here under the
    same keys - and one missing a column produces lines with that field unset
    rather than lines that lie about it.
    """
    built: list[Line] = []
    for index, item in enumerate(getattr(dataset, "rows", ()) or (), start=1):
        data = item if isinstance(item, dict) else getattr(item, "data", {}) or {}
        reference = str(data.get("invoice_number") or "").strip()
        if not reference:
            continue
        built.append(
            Line(
                reference=reference,
                amount=money(data.get("amount_excl_vat")),
                vat=money(data.get("vat_amount")),
                when=_as_date(data.get("invoice_date")),
                counterparty=str(data.get("counterparty_name") or "").strip(),
                row_number=getattr(item, "row_number", None) or index,
            )
        )
    return built


def _as_date(value: object) -> date | None:
    """A cell as a date, or nothing where it will not read as one.

    A value that does not parse is left unset rather than guessed at. The
    comparison then reports that it could not test the date, which is true,
    instead of a date difference against a value nobody could read.
    """
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], pattern).date()
        except ValueError:
            continue
    return None


def in_a_sentence(label: str) -> str:
    """A label as it reads inside a sentence: its first letter lowered, nothing else.

    Lowering the whole of it turned "The VAT return" into "the vat return" on
    every edge that named the return. And a label that opens on an acronym
    keeps it: "VAT deferred to the return" is not "vAT deferred".
    """
    first = label.split(" ", 1)[0]
    if len(first) > 1 and first.isupper():
        return label
    return label[:1].lower() + label[1:]


def _leg(left: Source, right: Source) -> Leg:
    meaning = EDGE_MEANING[(left.key, right.key)]
    label = f"{left.label} against {in_a_sentence(right.label)}"

    unavailable = [source for source in (left, right) if not source.available]
    if unavailable:
        return Leg(
            left=left.key,
            right=right.key,
            label=label,
            meaning=meaning,
            blocked=" ".join(source.absent for source in unavailable),
        )

    return Leg(
        left=left.key,
        right=right.key,
        label=label,
        meaning=meaning,
        net_difference=_difference(left.net, right.net),
        vat_difference=_difference(left.vat, right.vat),
    )


def _difference(left: Decimal | None, right: Decimal | None) -> Decimal | None:
    if left is None or right is None:
        return None
    return quantise(left - right)
