"""What a reconciliation figure is made of, when an auditor opens it.

Four numbers sit on each level of a bridge - declared, reconstructed, explained,
unexplained - and until now none of them could be interrogated. A difference an
auditor cannot open is a difference they cannot work, so this module answers the
only question that matters about each: what is behind it.

The four are behind in genuinely different ways, and flattening that would be
the lie worth avoiding:

**Declared** is one box on a form, or a few added together. There are no
transactions behind it at all - the taxpayer asserted a number. What can be
shown is which boxes were read and what each said, which is also how an auditor
sees whether the return itself is internally odd.

**Reconstructed** is a sum over a population, so every line behind it can be
listed. Largest first, because that is the order in which a difference is
usually found, and with the true count stated because the list is capped.

**Explained** is the reconciling items, each with the reason it was accepted and
whether the engine proposed it or an auditor confirmed it.

**Unexplained** is a residual. Nothing is behind it, and no amount of interface
can change that: it is what is left after the other three, and the honest answer
is the arithmetic plus the statement that no document in the case accounts for
it. Listing "candidate" transactions here would be inventing a cause, which is
precisely what the number is telling you nobody has.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import ZERO, quantise
from ..rules.reconciliation import BRIDGE_SOURCES
from .enums import ReconciliationKind
from .models import Dataset, InvestigationRound, Reconciliation, RegisterRow, RoundInput, VatReturnBox

#: How many contributing lines are returned. An auditor scanning for the line
#: that explains a difference works from the top; the rest are reachable from
#: the register itself, and the true count is always stated.
LINE_LIMIT = 200


class Figure(StrEnum):
    DECLARED = "declared"
    RECONSTRUCTED = "reconstructed"
    EXPLAINED = "explained"
    UNEXPLAINED = "unexplained"


class BreakdownSource(StrEnum):
    """How a figure came to be, which decides what can be shown behind it."""

    #: Summed over a population. Every contributing line can be listed.
    ROWS = "ROWS"
    #: Read off the return. Boxes, not transactions.
    BOXES = "BOXES"
    #: The reconciling items accepted against this difference.
    ITEMS = "ITEMS"
    #: What is left over. Nothing is behind it, by definition.
    RESIDUAL = "RESIDUAL"
    #: Computed from other bridges rather than from any population.
    DERIVED = "DERIVED"


@dataclass(frozen=True, slots=True)
class BreakdownLine:
    """One transaction contributing to a summed figure."""

    row_id: uuid.UUID
    row_number: int
    reference: str
    invoice_date: str
    counterparty: str
    description: str
    amount: Decimal | None
    #: The line's other half - the net beside the VAT, or the VAT beside the
    #: net - because a line that looks wrong is usually wrong in the pair.
    counterpart: Decimal | None


@dataclass(frozen=True, slots=True)
class BreakdownBox:
    """One box of the return standing behind a declared figure."""

    box_code: str
    label: str
    amount: Decimal | None
    vat: Decimal | None


@dataclass(frozen=True, slots=True)
class BreakdownItem:
    """One reconciling item, and who stood behind it."""

    category: str
    label: str
    amount: Decimal
    classified_by: str
    source: str


@dataclass(frozen=True, slots=True)
class Breakdown:
    """What one figure on the reconciliation screen is made of."""

    kind: ReconciliationKind
    figure: Figure
    label: str
    amount: Decimal | None
    source: BreakdownSource
    #: One sentence saying how this number came to be, in the auditor's terms.
    basis: str
    lines: tuple[BreakdownLine, ...] = ()
    #: Every contributing line, not just the ones listed.
    line_count: int = 0
    #: What those lines add up to. Equal to the figure when nothing is capped,
    #: and stated separately so a capped list is never read as the whole.
    line_total: Decimal | None = None
    boxes: tuple[BreakdownBox, ...] = ()
    items: tuple[BreakdownItem, ...] = ()


async def figure_breakdown(
    session: AsyncSession,
    round_: InvestigationRound,
    kind: ReconciliationKind,
    figure: Figure,
) -> Breakdown | None:
    """What one figure of one bridge is made of, for the round that built it."""
    record = await session.scalar(
        select(Reconciliation).where(Reconciliation.round_id == round_.id, Reconciliation.kind == kind)
    )
    if record is None:
        return None

    if figure is Figure.EXPLAINED:
        return _explained(record)
    if figure is Figure.UNEXPLAINED:
        return _unexplained(record)
    if figure is Figure.DECLARED:
        return await _declared(session, round_, record)
    return await _reconstructed(session, round_, record)


def _explained(record: Reconciliation) -> Breakdown:
    items = tuple(
        BreakdownItem(
            category=item.category.value,
            label=item.label,
            amount=item.amount,
            classified_by=item.classified_by.value,
            source=item.source,
        )
        for item in record.items
    )
    basis = (
        "Nothing structural accounts for any of this difference, so all of it is unexplained."
        if not items
        else (
            f"{len(items)} reconciling item(s), each a difference with a cause that can be "
            "pointed at. They are subtracted before anything is called unexplained, which is "
            "what stops a compliant importer being reported as a discrepancy."
        )
    )
    return Breakdown(
        kind=record.kind,
        figure=Figure.EXPLAINED,
        label=record.label,
        amount=record.explained,
        source=BreakdownSource.ITEMS,
        basis=basis,
        items=items,
    )


def _unexplained(record: Reconciliation) -> Breakdown:
    declared = record.declared
    reconstructed = record.reconstructed
    working = (
        f"{declared} declared less {reconstructed} reconstructed less {record.explained} explained."
        if declared is not None and reconstructed is not None
        else "One side of this comparison is not present, so no residual can be stated."
    )
    return Breakdown(
        kind=record.kind,
        figure=Figure.UNEXPLAINED,
        label=record.label,
        amount=record.unexplained,
        source=BreakdownSource.RESIDUAL,
        basis=f"{working} {_residual_basis(record)}",
    )


#: What is said about a residual nothing located. Unchanged, and still the
#: answer for every comparison putting a population against a box on a form.
NOTHING_BEHIND_IT = (
    "Nothing is behind this figure: it is what no document in the case accounts for, which is "
    "why it is the part that needs evidence rather than analysis. Naming transactions here "
    "would be inventing the cause the number exists to say nobody has."
)


def _residual_basis(record: Reconciliation) -> str:
    """Whether this residual could be put on rows, and what that is not.

    The refusal above is about a comparison with a declared box on one side.
    A box has no transactions behind it, so no matching produces a counterpart
    for it and anything named would be chosen for summing to the residual -
    which is the invention.

    A handful of comparisons put two populations against each other, and there
    the question has an answer that is not a choice: every row on both sides
    falls in exactly one group by a key its own file states, and the groups add
    back to the difference. What is reported is where it sits, not what caused
    it, and the distinction is kept in the words - a group only one side wrote
    under is an alignment nobody made rather than a difference.
    """
    located = record.located or {}
    groups = located.get("groups") or []
    if not groups:
        return NOTHING_BEHIND_IT

    key = located.get("key", "a key")
    worst = groups[0]
    rest = f" The other {len(groups) - 1} are listed beside it." if len(groups) > 1 else ""
    unaligned = located.get("unaligned", "0")
    return (
        f"Both sides of this comparison are populations, so it has been put on the {key} each "
        f"file states. {located.get('located', '0')} of the difference sits on {len(groups)} "
        f"{key} value(s) both files wrote under and disagreed about - the largest is {key} "
        f"{worst.get('key')}, where one side has {worst.get('declared')} and the other "
        f"{worst.get('reconstructed')}.{rest} The remaining {unaligned} is on {key} values only "
        "one side wrote under, which is an alignment nobody has made rather than a difference. "
        "Nothing here is a cause: these are the rows the figure sits on, and what they mean is "
        "still what the evidence has to settle."
    )


async def _declared(session: AsyncSession, round_: InvestigationRound, record: Reconciliation) -> Breakdown:
    source = BRIDGE_SOURCES.get(record.kind)
    dataset_id = await _round_dataset(session, round_, "VAT_RETURN")
    boxes: tuple[BreakdownBox, ...] = ()

    if dataset_id is not None and source is not None and source.boxes:
        found = (
            (
                await session.execute(
                    select(VatReturnBox).where(
                        VatReturnBox.dataset_id == dataset_id,
                        VatReturnBox.box_key.in_(source.boxes),
                    )
                )
            )
            .scalars()
            .all()
        )
        order = {key: index for index, key in enumerate(source.boxes)}
        boxes = tuple(
            BreakdownBox(box_code=box.box_code, label=box.label, amount=box.amount, vat=box.vat)
            for box in sorted(found, key=lambda b: order.get(b.box_key, 99))
        )

    return Breakdown(
        kind=record.kind,
        figure=Figure.DECLARED,
        label=record.label,
        amount=record.declared,
        source=BreakdownSource.BOXES,
        basis=(
            "Read off the return. There are no transactions behind a declared figure - the "
            "taxpayer asserted it, and whether the population supports it is exactly what the "
            "reconstruction beside it tests."
        ),
        boxes=boxes,
    )


async def _reconstructed(
    session: AsyncSession, round_: InvestigationRound, record: Reconciliation
) -> Breakdown:
    source = BRIDGE_SOURCES.get(record.kind)
    if source is None or source.dataset is None:
        return Breakdown(
            kind=record.kind,
            figure=Figure.RECONSTRUCTED,
            label=record.label,
            amount=record.reconstructed,
            source=BreakdownSource.DERIVED,
            basis=(
                "Computed from the two sides below rather than from a population of its own, "
                "so the lines behind it are the lines behind those. Open either side to reach "
                "them."
            ),
        )

    dataset_id = await _round_dataset(session, round_, source.dataset.value)
    if dataset_id is None:
        return Breakdown(
            kind=record.kind,
            figure=Figure.RECONSTRUCTED,
            label=record.label,
            amount=record.reconstructed,
            source=BreakdownSource.ROWS,
            basis="The register this figure was summed from is no longer attached to the case.",
        )

    counterpart_field = "vat_charged" if source.field == "amount_excl_vat" else "amount_excl_vat"
    column = getattr(RegisterRow, source.field)
    rows = (
        (
            await session.execute(
                select(RegisterRow).where(RegisterRow.dataset_id == dataset_id, column.is_not(None))
            )
        )
        .scalars()
        .all()
    )

    # Largest first: a difference is nearly always found at the top of this
    # list, and an auditor reading down it stops as soon as they recognise the
    # line. Row order would put the answer in an arbitrary place.
    rows.sort(key=lambda r: abs(getattr(r, source.field) or ZERO), reverse=True)
    total = quantise(sum((getattr(r, source.field) or ZERO for r in rows), start=ZERO))

    listed = tuple(
        BreakdownLine(
            row_id=r.id,
            row_number=r.row_number,
            reference=r.invoice_number or f"row {r.row_number}",
            invoice_date=r.invoice_date.isoformat() if r.invoice_date else "",
            counterparty=r.counterparty_name or r.counterparty_tax_id or "",
            description=(r.description or "")[:200],
            amount=getattr(r, source.field),
            counterpart=getattr(r, counterpart_field),
        )
        for r in rows[:LINE_LIMIT]
    )

    capped = len(rows) > LINE_LIMIT
    basis = f"Summed over {len(rows)} line(s) of the register, largest first." + (
        f" The {LINE_LIMIT} largest are listed; every line is counted in the total." if capped else ""
    )
    return Breakdown(
        kind=record.kind,
        figure=Figure.RECONSTRUCTED,
        label=record.label,
        amount=record.reconstructed,
        source=BreakdownSource.ROWS,
        basis=basis,
        lines=listed,
        line_count=len(rows),
        line_total=total,
    )


async def _round_dataset(session: AsyncSession, round_: InvestigationRound, kind: str) -> uuid.UUID | None:
    """The dataset version this round actually ran against.

    Pinned rather than current. A register replaced since the round was run
    would otherwise explain that round's figure with rows it never saw, which
    is a quieter kind of wrong than showing nothing.
    """
    return await session.scalar(
        select(RoundInput.dataset_id)
        .join(Dataset, Dataset.id == RoundInput.dataset_id)
        .where(RoundInput.round_id == round_.id, RoundInput.kind == kind)
        .limit(1)
    )
