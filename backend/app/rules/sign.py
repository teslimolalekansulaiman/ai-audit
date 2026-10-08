"""Which way a register writes its amounts, settled by the file rather than assumed.

A purchase register arrived with all 78 of its lines negative. Six checks read
those signs through without an opinion and reported them against the taxpayer:
two Criticals claiming SAR 171,508.68 of over-declared input tax, two Highs
claiming SAR 2,286,782.64 and SAR 343,017.36 unexplained, and two Mediums
reading the whole register as credit notes. Every one of the six was an
artefact of a minus sign, on a file that ties to the return exactly.

The engine already knew this was coming and deliberately refused to fix it.
Deciding that an all-negative register means a sign convention rather than a
quarter of reversals is inventing an accounting convention, so the observation
explained the findings and left them standing. That was the right call while
the only evidence was the register itself.

It is the wrong call once the return is on the case, because then the file can
answer. A register whose amounts read as magnitudes agree with the box they
belong to, and disagree with it as written, has settled its own convention: it
is arithmetic over two documents the taxpayer filed, not a convention anybody
chose. A quarter of genuine reversals does not reconcile to a positive declared
figure by coincidence.

So this module answers one question and answers it with subtraction. Where it
can, every rule downstream reads magnitudes and the six findings do not arise;
where it cannot - no return, or the magnitude does not tie either - nothing is
decided, the amounts pass through exactly as written, and the auditor is told
what the file left open.

Two details carry the weight:

- **A credit note is never flipped.** What identifies one is the invoice it
  references, not its sign, because both conventions for writing one are in
  use. :meth:`RowView.contributes` already forces a note to reduce whichever
  sign it carries, so the candidate total is built through it and a note keeps
  reducing the population under either reading.
- **The tie must be exclusive.** The magnitude has to agree where the figure as
  written does not. A register summing to zero agrees both ways and has settled
  nothing, and a file that already reconciles needs no help from here.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..domain.money import TolerancePolicy
from ..domain.vat_return import INPUT_VAT_BOXES, OUTPUT_VAT_BOXES
from ..investigation.enums import DatasetKind
from .registry import RegisterView, ReturnView

ZERO = Decimal("0.00")

#: Fewer lines than this and a total agreeing one way rather than the other is
#: as likely to be arithmetic luck as a convention.
ENOUGH = 5

#: What each register is compared against: the box stating its value, and the
#: boxes stating its tax. Either answering is enough - a file may carry a
#: readable total and an unreadable tax line, or the reverse.
_AGAINST: dict[DatasetKind, tuple[str, tuple[str, ...]]] = {
    DatasetKind.PURCHASE_REGISTER: ("total_purchases", INPUT_VAT_BOXES),
    DatasetKind.SALES_REGISTER: ("total_sales", OUTPUT_VAT_BOXES),
    # Against their own boxes, by value only. Neither carries tax a supplier
    # charged, so there is no tax figure on the file for a box to settle.
    DatasetKind.EXEMPT_PURCHASES: ("exempt_purchases", ()),
    DatasetKind.REVERSE_CHARGE_PURCHASES: ("imports_reverse_charge", ()),
}
#: The listings were absent until they were read by checks of their own. A
#: settlement is reported through :mod:`app.rules.profile`, which speaks for
#: the files the checks read, and settling a listing before that would have
#: negated a file and said nothing about having done it. They are read now, and
#: a listing against its own box is a cleaner anchor than either register.


@dataclass(frozen=True, slots=True)
class Settlement:
    """What the two documents together settled about one register's signs.

    Kept whole rather than reduced to a boolean because every screen that shows
    a figure off this register needs to say what was done to it. A register
    silently negated is a worse defect than the one this fixes.
    """

    #: The box that answered, and the figure it states.
    box: str
    declared: Decimal
    #: The register's total as the file writes it, and read as magnitudes.
    as_written: Decimal
    as_magnitudes: Decimal
    #: How many lines were negated. Credit notes are excluded and counted apart.
    negated: int
    notes_left_alone: int

    @property
    def statement(self) -> str:
        return (
            f"Every line in this register is written negative. Read as magnitudes the register "
            f"totals {self.as_magnitudes}, which agrees with the {self.declared} the return states; "
            f"as written it totals {self.as_written}, which does not."
        )

    @property
    def consequence(self) -> str:
        return (
            f"The return settles the convention: the export carries these amounts on the credit "
            f"side. {self.negated} line(s) are read as positive on that basis"
            + (
                f", and {self.notes_left_alone} credit note(s) keep reducing the period."
                if self.notes_left_alone
                else "."
            )
            + " Nothing below reports the sign itself as a finding."
        )


def settle(
    register: RegisterView,
    declared: ReturnView | None,
    tolerance: TolerancePolicy,
) -> Settlement | None:
    """Whether the return says how to read this register's signs.

    ``None`` means it does not, which is the ordinary answer and the safe one.
    """
    if declared is None or register.kind not in _AGAINST:
        return None

    rows = [r for r in register.rows if r.amount_excl_vat is not None or r.vat_charged is not None]
    if len(rows) < ENOUGH:
        return None

    # The convention is only in question where the file is wholly on one side.
    # A mixed-sign register is reversals among invoices, which is a finding
    # about the taxpayer and not a property of the export.
    amounts = [r.amount_excl_vat for r in rows if r.amount_excl_vat is not None]
    if not amounts or any(a > ZERO for a in amounts):
        return None

    amount_box, vat_boxes = _AGAINST[register.kind]
    candidates = (
        (amount_box, declared.amount(amount_box), lambda r: r.amount_excl_vat),
        (_name(vat_boxes), _sum_boxes(declared, vat_boxes), lambda r: r.vat_charged),
    )

    for box, stated, read in candidates:
        if stated is None or stated == ZERO:
            continue
        written = _total(rows, read, magnitude=False)
        magnitudes = _total(rows, read, magnitude=True)
        if written == magnitudes:
            # Nothing to choose between; the register is not really one-sided
            # on this measure.
            continue
        if not tolerance.within_aggregate(magnitudes - stated):
            continue
        if tolerance.within_aggregate(written - stated):
            # It already agreed as written. There was never a question.
            continue
        notes = sum(1 for r in rows if r.is_credit_note)
        return Settlement(
            box=box,
            declared=stated,
            as_written=written,
            as_magnitudes=magnitudes,
            negated=len(rows) - notes,
            notes_left_alone=notes,
        )
    return None


def apply(register: RegisterView, settlement: Settlement) -> None:
    """Read the register the way the return says to, once and in place.

    Every money field moves together. Flipping the net and leaving the tax
    would produce a line whose own arithmetic contradicts itself, which is a
    worse thing to hand a rule than the sign was.
    """
    for row in register.rows:
        if row.is_credit_note:
            continue
        row.amount_excl_vat = _magnitude(row.amount_excl_vat)
        row.vat_charged = _magnitude(row.vat_charged)
        row.total_incl_vat = _magnitude(row.total_incl_vat)
        row.non_recoverable_amount = _magnitude(row.non_recoverable_amount)
        row.foreign_net_amount = _magnitude(row.foreign_net_amount)
        row.foreign_vat = _magnitude(row.foreign_vat)

    register.total_amount = _total(register.rows, lambda r: r.amount_excl_vat, magnitude=False)
    register.total_vat = _total(register.rows, lambda r: r.vat_charged, magnitude=False)
    register.total_gross = _total(register.rows, lambda r: r.total_incl_vat, magnitude=False)
    register.sign_settled = settlement


def _magnitude(value: Decimal | None) -> Decimal | None:
    return value if value is None else abs(value)


def _total(rows, read, *, magnitude: bool) -> Decimal:
    """The population total under one reading, credit notes still reducing."""
    total = ZERO
    for row in rows:
        value = read(row)
        if value is None:
            continue
        contributed = row.contributes(abs(value) if magnitude else value)
        if contributed is not None:
            total += contributed
    return total


def _sum_boxes(declared: ReturnView, keys: tuple[str, ...]) -> Decimal | None:
    stated = [declared.vat(key) for key in keys]
    present = [value for value in stated if value is not None]
    return sum(present, ZERO) if present else None


def _name(keys: tuple[str, ...]) -> str:
    return keys[0] if len(keys) == 1 else " + ".join(keys)
