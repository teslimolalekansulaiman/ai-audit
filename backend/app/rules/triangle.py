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

What this module does *not* do is invent the third source. The e-invoice extract
has no defined shape here yet - whether it carries line detail or invoice
totals, whether the buyer's identifier is present on the purchase side, whether
it covers cleared invoices only. Guessing any of that would be inventing a
document mapping. So the framework is complete and the source reports itself
absent, each leg that needs it says which source it was waiting for, and the
triangulation says plainly that it could not be drawn. That is the honest state,
and it is the state a real case is in until the extract arrives.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..domain.money import quantise
from ..investigation.enums import DatasetKind, ReconciliationSide
from .registry import RegisterView, RuleContext

#: A difference below which two sources agree. Rounding, not a discrepancy.
NOISE = Decimal("1.00")


class SourceKey(StrEnum):
    """Who is asserting the figure."""

    REGISTER = "REGISTER"
    RETURN = "RETURN"
    E_INVOICE = "E_INVOICE"


SOURCE_LABELS: dict[SourceKey, str] = {
    SourceKey.REGISTER: "The taxpayer's register",
    SourceKey.RETURN: "The VAT return",
    SourceKey.E_INVOICE: "Cleared e-invoices",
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

    @property
    def available(self) -> bool:
        return not self.absent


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

    @property
    def drawn(self) -> bool:
        return not self.blocked

    @property
    def agrees(self) -> bool | None:
        """Whether the two sources agree, or None where the leg was not drawn."""
        if not self.drawn or self.vat_difference is None:
            return None
        return abs(self.vat_difference) < NOISE


@dataclass(frozen=True, slots=True)
class Triangle:
    """One side of the return, seen from every source that can speak to it."""

    side: ReconciliationSide
    label: str
    sources: tuple[Source, ...]
    legs: tuple[Leg, ...]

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
        if len(drawn) != len(EDGES):
            return None

        disagreeing = [leg for leg in drawn if leg.agrees is False]
        if len(disagreeing) != 2:
            return None

        # The odd source is the one both disagreeing edges touch.
        first, second = disagreeing
        shared = {first.left, first.right} & {second.left, second.right}
        return next(iter(shared)) if len(shared) == 1 else None

    def reading(self) -> str:
        """What the triangle establishes, in the auditor's terms."""
        missing = [source for source in self.sources if not source.available]
        if missing:
            names = ", ".join(source.label.lower() for source in missing)
            return (
                f"Two of the three sources are here; {names} is not, so only one of the three "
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
        if all(leg.agrees for leg in self.legs if leg.drawn):
            return "All three sources agree, which is the strongest clean result available here."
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
        label=label,
        sources=sources,
        legs=tuple(_leg(by_key[left], by_key[right]) for left, right in EDGES),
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
    """The authority's own record of what was cleared.

    Reports itself absent rather than guessed. The extract's shape is not
    defined anywhere in this repository or in the specification - line detail or
    invoice totals, whether the counterparty identifier is carried on the
    purchase side - and inventing one would be inventing a document mapping.
    When the format arrives this is the single place that changes; every leg,
    reading and screen above it already handles the source being present.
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
    rows = getattr(dataset, "rows", ())
    return Source(
        key=SourceKey.E_INVOICE,
        label=SOURCE_LABELS[SourceKey.E_INVOICE],
        net=getattr(dataset, "total_amount", None),
        vat=getattr(dataset, "total_vat", None),
        lines=len(rows),
    )


def _leg(left: Source, right: Source) -> Leg:
    meaning = EDGE_MEANING[(left.key, right.key)]
    label = f"{left.label} against {right.label.lower()}"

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
