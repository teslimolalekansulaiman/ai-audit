"""The shape each side of a case makes from the documents that speak to it.

A two-way reconciliation says the figures differ. It cannot say which of them
is wrong, because with two numbers and one difference there is nothing to break
the tie. Three sources can, and the platform has drawn that picture for sales
and purchases since the e-invoice extract was the only third source available.

The catalogue has since put three more closed loops on the case, and they were
there all along:

    imports     the return, the purchase register and the customs declarations.
                Input tax claimed, the register against the declarations, and
                the import VAT the return states against what the border says
    exports     the return, the sales register and the export declarations
    the books   the return, the sales register and the trial balance - revenue
                as the ledger keeps it against the registers, and the output
                tax control account against the return

    cash        the return, the sales register and the bank. The third edge
                was missing for as long as the only bank comparison ran against
                the register; the receipts against the return closed it, and
                this is the strongest loop on the platform because the bank is
                the one document the taxpayer did not write

**Nothing here computes a figure.** Every edge takes its difference from the
reconciliation the round already stored, so the picture and the tiles beneath
it cannot disagree: one arithmetic, one answer. What this module decides is
which sources a side has, which edges could be drawn between them, and what
the pattern of agreement points at.

Three edge states, and the third is the one the old picture could not express.
An edge is drawn, or it is waiting on a document the case does not hold, or it
is *held* - the documents are both here and the comparison still cannot be
made, because an account has not been classified or the analysis does not exist
yet. Waiting is answered with an upload; held never is, and a screen that drew
them the same way would send the taxpayer a letter asking for a document they
already sent.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..investigation.enums import (
    RECONCILIATION_SIDES,
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from ..rules.recon_catalogue import spec_for
from ..rules.triangle import SOURCE_LABELS, Leg, Source, SourceKey, Triangle, in_a_sentence

#: Which dataset establishes each source. A source whose dataset is not on the
#: case is drawn absent rather than omitted: an auditor has no reason to doubt
#: a comparison they cannot see is missing.
POINT_DATASET: dict[SourceKey, DatasetKind] = {
    SourceKey.RETURN: DatasetKind.VAT_RETURN,
    SourceKey.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    SourceKey.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
    SourceKey.CUSTOMS_IMPORT: DatasetKind.CUSTOMS_IMPORT,
    SourceKey.CUSTOMS_EXPORT: DatasetKind.CUSTOMS_EXPORT,
    SourceKey.LEDGER: DatasetKind.TRIAL_BALANCE,
    SourceKey.BANK: DatasetKind.BANK_STATEMENT,
}


@dataclass(frozen=True, slots=True)
class Shape:
    """One closed loop of three sources, and the comparison on each edge."""

    side: ReconciliationSide
    key: str
    label: str
    points: tuple[SourceKey, SourceKey, SourceKey]
    #: Each edge as (one source, the other, the reconciliation that joins them).
    #: Every edge names a kind in the catalogue - an edge with no comparison
    #: behind it would be a line drawn to make a picture look complete.
    #: Each edge is two points and the comparison between them - or, where a
    #: file may not support the strongest one, the comparisons in the order
    #: they are preferred. The first that the round actually drew is the one
    #: shown, so an edge degrades to a weaker basis rather than vanishing.
    edges: tuple[tuple[SourceKey, SourceKey, ReconciliationKind | tuple[ReconciliationKind, ...]], ...]


SHAPES: tuple[Shape, ...] = (
    Shape(
        side=ReconciliationSide.BORDER,
        key="BORDER_IMPORTS",
        label="Imports",
        points=(SourceKey.RETURN, SourceKey.PURCHASE_REGISTER, SourceKey.CUSTOMS_IMPORT),
        edges=(
            (SourceKey.RETURN, SourceKey.PURCHASE_REGISTER, ReconciliationKind.INPUT_VAT),
            (
                SourceKey.PURCHASE_REGISTER,
                SourceKey.CUSTOMS_IMPORT,
                ReconciliationKind.IMPORTS_VS_PURCHASES,
            ),
            # Tax where the register states it; the value assessed where it does
            # not. A customs extract carrying no tax column left this edge
            # undrawn and reported "one side of this comparison is not stated" -
            # over a return that stated both import boxes, as nil, while the
            # customs system held the declarations that contradict them.
            (
                SourceKey.RETURN,
                SourceKey.CUSTOMS_IMPORT,
                (
                    ReconciliationKind.IMPORT_VAT_VS_RETURN,
                    ReconciliationKind.IMPORTS_VALUE_VS_RETURN,
                ),
            ),
        ),
    ),
    Shape(
        side=ReconciliationSide.BORDER,
        key="BORDER_EXPORTS",
        label="Exports",
        points=(SourceKey.RETURN, SourceKey.SALES_REGISTER, SourceKey.CUSTOMS_EXPORT),
        edges=(
            (SourceKey.RETURN, SourceKey.SALES_REGISTER, ReconciliationKind.SALES),
            (
                SourceKey.SALES_REGISTER,
                SourceKey.CUSTOMS_EXPORT,
                ReconciliationKind.EXPORTS_VS_SALES,
            ),
            (SourceKey.RETURN, SourceKey.CUSTOMS_EXPORT, ReconciliationKind.EXPORTS_VS_RETURN),
        ),
    ),
    Shape(
        side=ReconciliationSide.CASH,
        key="CASH",
        label="Money in against what was declared",
        points=(SourceKey.RETURN, SourceKey.SALES_REGISTER, SourceKey.BANK),
        edges=(
            (SourceKey.RETURN, SourceKey.SALES_REGISTER, ReconciliationKind.SALES),
            (
                SourceKey.SALES_REGISTER,
                SourceKey.BANK,
                ReconciliationKind.BANK_RECEIPTS_VS_SALES,
            ),
            (SourceKey.RETURN, SourceKey.BANK, ReconciliationKind.BANK_RECEIPTS_VS_RETURN),
        ),
    ),
    Shape(
        side=ReconciliationSide.BOOKS,
        key="BOOKS",
        label="The books against the declaration",
        points=(SourceKey.RETURN, SourceKey.SALES_REGISTER, SourceKey.LEDGER),
        edges=(
            (SourceKey.RETURN, SourceKey.SALES_REGISTER, ReconciliationKind.SALES),
            (SourceKey.SALES_REGISTER, SourceKey.LEDGER, ReconciliationKind.BOOKS_REVENUE),
            (SourceKey.RETURN, SourceKey.LEDGER, ReconciliationKind.BOOKS_OUTPUT_VAT),
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class Split:
    """One population divided into parts, each answering to its own counterpart.

    Not every relationship between two documents is a triangle, and not every
    one is a single pair. Where one document divides into parts that each
    answer to a different part of another, the picture is a fork - and drawing
    it as two unrelated two-way comparisons loses the fact that the parts add
    up, which is the most useful thing about it.

    The import regimes are the standing case. The return holds two boxes for
    imports and the register holds one population, and which box a declaration
    belongs to is settled by whether the border collected tax on it. Read as
    two separate comparisons, a shortfall on one box and an excess on the other
    are two unrelated differences. Read as a fork, they are one movement of
    value between two boxes that sum to the same total - which is a different
    question, and usually the right one.

    The parts are never summed here. Each edge carries the residual the round
    computed for it, and whether they offset is the auditor's reading of the
    picture rather than a figure this module produces.
    """

    side: ReconciliationSide
    key: str
    label: str
    #: The source that divides. Drawn once, on its own.
    whole: SourceKey
    #: The source whose parts each division answers to.
    counterpart: SourceKey
    #: Each part: what to call it, and the comparison that draws it - or the
    #: comparisons, strongest first, as an edge of a triangle may name them.
    parts: tuple[tuple[str, ReconciliationKind | tuple[ReconciliationKind, ...]], ...]
    #: What the parts add up to, said once. Never computed - a sentence about
    #: the arithmetic, not the arithmetic.
    sums_to: str = ""


SPLITS: tuple[Split, ...] = (
    Split(
        side=ReconciliationSide.BORDER,
        key="BORDER_IMPORT_REGIMES",
        label="Imports by regime",
        whole=SourceKey.CUSTOMS_IMPORT,
        counterpart=SourceKey.RETURN,
        parts=(
            ("VAT paid at the border", ReconciliationKind.IMPORTS_PAID_VS_RETURN),
            # The deferred goods against box 9 alone where nothing separates the
            # services the same box declares; where the reverse-charge listing
            # does, the box against both is the deferred part's measure, and the
            # comparison it replaced has no figure of its own to draw.
            (
                "VAT deferred to the return",
                (
                    ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN,
                    ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES,
                ),
            ),
        ),
        sums_to=(
            "The two parts are the whole import population, and the two boxes are everything the "
            "return declares for it. A shortfall on one beside an excess on the other is value in "
            "the wrong box rather than two separate differences."
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class DrawnSplit:
    """One fork, in the state the evidence and the round leave it in."""

    side: ReconciliationSide
    key: str
    label: str
    whole: Source
    counterpart: Source
    sums_to: str
    #: Each part, as its name and the edge that draws it.
    parts: tuple[tuple[str, Leg], ...]

    @property
    def legs(self) -> tuple[Leg, ...]:
        return tuple(leg for _, leg in self.parts)

    def reading(self) -> str:
        """What the pattern of the parts points at, in words.

        Three readings, and the middle one is why the fork is drawn at all: two
        residuals of opposite sign on parts that sum to a fixed total are one
        movement between the boxes, not two unrelated gaps.
        """
        drawn = [leg for leg in self.legs if leg.drawn and leg.difference is not None]
        if len(drawn) < len(self.parts):
            return "Not every part could be drawn, so the parts cannot be read against each other."
        if all(leg.agrees for leg in drawn):
            return "Each part agrees with the box that declares it."
        # Only the parts that differ have a direction. A part that agrees was
        # being read as differing "in the same direction" as the one that did
        # not, which said the whole population was out over a single part.
        differing = [(name, leg) for name, leg in self.parts if leg.drawn and not leg.agrees]
        if len(differing) == 1:
            name, leg = differing[0]
            how = "" if leg.question else ", and only in the direction that is not a question for it"
            return (
                f"Only one part differs - {in_a_sentence(name)}{how}{measured_elsewhere(self.side, leg)}. "
                "The other agrees with the box that declares it."
            )
        legs = [leg for _, leg in differing]
        opposed = any(leg.difference > 0 for leg in legs) and any(leg.difference < 0 for leg in legs)
        if opposed:
            return (
                "The parts differ in opposite directions, which is what value declared under the "
                "wrong regime looks like. Read them together before treating either as a shortfall."
            )
        return "The parts differ in the same direction, so the whole population is out, not its split."


#: A side of the reconciliation screen, as a sentence names it.
SIDE_IN_A_SENTENCE: dict[ReconciliationSide, str] = {
    ReconciliationSide.OVERVIEW: "net position",
    ReconciliationSide.SALES: "sales",
    ReconciliationSide.PURCHASES: "purchases",
    ReconciliationSide.BORDER: "border",
    ReconciliationSide.BOOKS: "books",
    ReconciliationSide.CASH: "bank",
}


def measured_elsewhere(side: ReconciliationSide, leg: Leg) -> str:
    """Where a part drawn here is measured, when that is another side's comparison.

    The import regimes are drawn on the border, and the deferred part is
    measured against box 9 together with the services the same box declares -
    a purchases comparison. Drawn here without saying so, the border's picture
    showed -540,847.53 under a side that said it reconciled, and the figure's
    own comparison was a screen away with nothing pointing to it.
    """
    home = RECONCILIATION_SIDES.get(leg.kind) if leg.kind is not None else None
    if home is None or home is side:
        return ""
    from .recon_labels import BRIDGE_LABELS

    name = BRIDGE_LABELS.get(leg.kind, leg.label)
    return f", measured on the {SIDE_IN_A_SENTENCE.get(home, home.value.lower())} side under “{name}”"


@dataclass(frozen=True, slots=True)
class Stored:
    """What the round concluded about one comparison, as this module needs it.

    A narrow view rather than the record itself, so the shape does not depend on
    the storage layer and can be built in a test from three values.
    """

    kind: ReconciliationKind
    status: ReconciliationStatus
    #: The residual, whatever it measures. None where nothing was computed.
    unexplained: object | None = None
    #: What was in the way, where nothing ran.
    blocked_by: str = ""
    #: Why a residual left standing is not a question, where the comparison
    #: concludes one way only. An edge carrying one is drawn as the figure it
    #: is, and not in the colour of a difference to account for.
    note: str = ""


def shapes_for(
    side: ReconciliationSide, held_datasets: set[DatasetKind], stored: dict[ReconciliationKind, Stored]
) -> list[Triangle]:
    """Every closed loop this side makes, drawn from what the round concluded.

    Returns an empty list for a side that makes no loop - the net position and
    cash - rather than an empty picture, because a triangle with no edges says
    the sources could not be compared when the truth is that this side is not
    three-cornered.

    A loop with nothing drawn on it at all is dropped for a different reason. A
    dashed point beside two solid edges is worth drawing: it says where the
    missing document would sit and what it would settle. Three dashed edges say
    only that a document is missing, which the list of what one more upload
    would open already says in counts - and a border card carrying a real
    imports picture beside an empty exports one has spent half its space
    repeating that.
    """
    drawn = (_draw(shape, held_datasets, stored) for shape in SHAPES if shape.side is side)
    return [shape for shape in drawn if any(leg.drawn or leg.held for leg in shape.legs)]


def splits_for(
    side: ReconciliationSide, held_datasets: set[DatasetKind], stored: dict[ReconciliationKind, Stored]
) -> list[DrawnSplit]:
    """Every fork this side makes, drawn from what the round concluded.

    Dropped where no part could be drawn at all, for the same reason an empty
    triangle is: a picture whose every edge is dashed says only that a document
    is missing, and the list of what one more upload would open already says
    that in counts.
    """
    drawn = [_fork(split, held_datasets, stored) for split in SPLITS if split.side is side]
    return [fork for fork in drawn if any(leg.drawn or leg.held for leg in fork.legs)]


def _fork(split: Split, held: set[DatasetKind], stored: dict[ReconciliationKind, Stored]) -> DrawnSplit:
    parts = tuple(
        (name, _edge(split.whole, split.counterpart, _preferred(kinds, stored), held, stored))
        for name, kinds in split.parts
    )
    legs = tuple(leg for _, leg in parts)
    return DrawnSplit(
        side=split.side,
        key=split.key,
        label=split.label,
        whole=_point(split.whole, legs, held),
        counterpart=_point(split.counterpart, legs, held),
        sums_to=split.sums_to,
        parts=parts,
    )


def edge_kinds(
    kinds: ReconciliationKind | tuple[ReconciliationKind, ...],
) -> tuple[ReconciliationKind, ...]:
    """Every comparison an edge will accept, strongest first.

    One definition, because an edge may name one basis or several and both the
    drawing below and anything checking that each edge has a comparison behind
    it have to read the same thing. Two readings of that is how an edge with no
    catalogue entry gets drawn - a line that only makes the picture look
    complete.
    """
    return (kinds,) if isinstance(kinds, ReconciliationKind) else tuple(kinds)


def _preferred(
    kinds: ReconciliationKind | tuple[ReconciliationKind, ...],
    stored: dict[ReconciliationKind, Stored],
) -> ReconciliationKind:
    """The first basis the round drew, or the strongest one if it drew none.

    Falling back to the first keeps the edge's explanation the one an auditor
    expects: where nothing was drawn, the reason reported is the preferred
    comparison's, not whichever alternative happened to be listed last.
    """
    wanted = edge_kinds(kinds)
    for kind in wanted:
        found = stored.get(kind)
        if found is not None and found.unexplained is not None:
            return kind
    return wanted[0]


def _draw(shape: Shape, held: set[DatasetKind], stored: dict[ReconciliationKind, Stored]) -> Triangle:
    legs = tuple(
        _edge(left, right, _preferred(kinds, stored), held, stored) for left, right, kinds in shape.edges
    )
    return Triangle(
        side=shape.side,
        key=shape.key,
        label=shape.label,
        sources=tuple(_point(key, legs, held) for key in shape.points),
        legs=legs,
    )


def _edge(
    left: SourceKey,
    right: SourceKey,
    kind: ReconciliationKind,
    held: set[DatasetKind],
    stored: dict[ReconciliationKind, Stored],
) -> Leg:
    """One edge, in the state the evidence and the round leave it in.

    The catalogue supplies what this edge is and why it is worth drawing, so the
    two never drift apart: an edge is only ever the comparison behind it.
    """
    spec = spec_for(kind)
    label = spec.title if spec is not None else kind.value
    meaning = spec.why if spec is not None else ""

    absent = [key for key in (left, right) if POINT_DATASET.get(key) not in held]
    if absent:
        names = ", ".join(_dataset_label(key) for key in absent)
        return Leg(
            left=left,
            right=right,
            kind=kind,
            label=label,
            meaning=meaning,
            blocked=f"the {names} is not on this case",
        )

    found = stored.get(kind)
    if found is None:
        return Leg(
            left=left,
            right=right,
            kind=kind,
            label=label,
            meaning=meaning,
            blocked="this comparison was not attempted in the round on screen",
        )

    if found.status is ReconciliationStatus.NOT_COMPARABLE:
        return Leg(
            left=left,
            right=right,
            kind=kind,
            label=label,
            meaning=meaning,
            held=found.blocked_by or "the two sides cannot be compared yet",
        )

    if found.status is ReconciliationStatus.NOT_RUN or found.unexplained is None:
        return Leg(
            left=left,
            right=right,
            kind=kind,
            label=label,
            meaning=meaning,
            blocked=found.blocked_by or "one side of this comparison is not stated",
        )

    # The figure is the round's, not this module's. Whether it measures tax or
    # consideration is the catalogue's business, and the edge carries it under
    # the name the level below it uses.
    return Leg(
        left=left,
        right=right,
        kind=kind,
        label=label,
        meaning=meaning,
        vat_difference=found.unexplained,
        question=not (found.status is ReconciliationStatus.EXPLAINED and found.note),
    )


def _point(key: SourceKey, legs: tuple[Leg, ...], held: set[DatasetKind]) -> Source:
    """One source, and whether it is here, absent, or here and unusable.

    The third state is the one worth the code. A trial balance whose accounts
    nobody has classified is attached and useless, and drawing it as absent
    would send the auditor looking for a document they already have.
    """
    if POINT_DATASET.get(key) not in held:
        return Source(
            key=key,
            label=SOURCE_LABELS[key],
            absent=f"No {_dataset_label(key)} is attached to this case.",
        )

    touching = [leg for leg in legs if key in (leg.left, leg.right)]
    if touching and all(leg.held for leg in touching):
        return Source(key=key, label=SOURCE_LABELS[key], unusable=touching[0].held)
    return Source(key=key, label=SOURCE_LABELS[key])


#: What an auditor calls the document behind each source, for the sentence that
#: says what is missing. The source labels themselves are longer than a node.
_DATASET_LABELS: dict[SourceKey, str] = {
    SourceKey.RETURN: "VAT return",
    SourceKey.SALES_REGISTER: "sales register",
    SourceKey.PURCHASE_REGISTER: "purchase register",
    SourceKey.CUSTOMS_IMPORT: "import declarations",
    SourceKey.CUSTOMS_EXPORT: "export declarations",
    SourceKey.LEDGER: "trial balance",
    SourceKey.BANK: "bank statement",
    SourceKey.REGISTER: "register",
    SourceKey.E_INVOICE: "e-invoice extract",
}


def _dataset_label(key: SourceKey) -> str:
    return _DATASET_LABELS.get(key, key.value.lower())
