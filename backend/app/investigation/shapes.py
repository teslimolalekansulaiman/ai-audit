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

Cash is deliberately not one. The bank speaks to recorded revenue and to the
purchase register, and nothing in the catalogue closes the third edge between
those two. Drawing a triangle there would be inventing a comparison the engine
does not make, so cash keeps its comparisons and draws no shape.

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
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from ..rules.recon_catalogue import spec_for
from ..rules.triangle import SOURCE_LABELS, Leg, Source, SourceKey, Triangle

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
    edges: tuple[tuple[SourceKey, SourceKey, ReconciliationKind], ...]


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
            (SourceKey.RETURN, SourceKey.CUSTOMS_IMPORT, ReconciliationKind.IMPORT_VAT_VS_RETURN),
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


def _draw(shape: Shape, held: set[DatasetKind], stored: dict[ReconciliationKind, Stored]) -> Triangle:
    legs = tuple(_edge(left, right, kind, held, stored) for left, right, kind in shape.edges)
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
