"""Where a difference sits, when both sides of a comparison are populations.

:mod:`app.investigation.breakdown` says of a residual that nothing is behind it
and that naming transactions there would be inventing the cause the number
exists to say nobody has. That is right, and it is right about the comparison
it was written for: one side of those is a box on a return, and a box has no
rows behind it at all. No amount of matching produces a counterpart for a
number a taxpayer asserted.

Six comparisons are not like that. A customs extract against an export listing,
an import listing against a purchase register - both sides are rows, and rows
can be put side by side. What this module does is not selection and is not
candidacy: every row on both sides is placed in exactly one bucket by a key its
own file states, and the buckets add back to the difference. Nothing is chosen
for summing to the residual, which is the thing that would be invention.

What it buys is the difference between two sentences. "Exports differ from the
declarations customs cleared by 9,375.05, reconcile this" is the first. The
second is what the same data says once aligned on the quantity both files
state: one shipment of 25.486 tonnes, declared at the border for 62,817.23 and
invoiced at 53,442.23, and 0.05 of rounding spread over ten declarations the
listing writes as three invoices. One of those is a question an auditor can put
to a taxpayer in a sentence.

**The key is never the value.** Aligning on the figure under comparison would
match every row that agrees and strand every row that does not, which is the
difference restated rather than located. A key is something a file says about a
supply besides its price - how much of it there was, which document it was, the
day it moved.

**A row stating no key is not dropped.** It goes in a bucket of its own with
the rest, and the partition reports how much of each side it could not place.
An alignment that placed a tenth of the population and reported one group as
the answer would be worse than no alignment at all.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..domain.money import ZERO, quantise

#: What a row offered to the partition: the key it states, and what it is worth.
#: ``None`` for the key means the file said nothing this alignment can read.
Keyed = tuple[str | None, Decimal]


@dataclass(frozen=True, slots=True)
class Group:
    """One key, and what each side of the comparison put under it."""

    key: str
    left: Decimal
    right: Decimal
    left_rows: int
    right_rows: int

    @property
    def difference(self) -> Decimal:
        return quantise(self.left - self.right)

    @property
    def on_both(self) -> bool:
        return bool(self.left_rows and self.right_rows)

    @property
    def disagrees(self) -> bool:
        """Both sides wrote under this key and wrote different figures."""
        return self.on_both and self.difference != ZERO


@dataclass(frozen=True, slots=True)
class Partition:
    """A difference split by a key, into buckets that add back to it.

    The three the reader acts on are different claims and are kept apart.
    A group both sides wrote under and disagreed on is a difference about one
    identifiable thing. A group only one side wrote under is not a difference
    at all until somebody says what it corresponds to - it is an alignment this
    could not make, and saying so is what stops the two being read as one.
    """

    key_label: str
    groups: tuple[Group, ...]
    #: Value whose row stated no key, each side. Reported rather than placed.
    left_unkeyed: Decimal
    right_unkeyed: Decimal
    left_unkeyed_rows: int
    right_unkeyed_rows: int

    @property
    def disagreeing(self) -> tuple[Group, ...]:
        """Groups both sides wrote under, worst first."""
        return tuple(sorted((g for g in self.groups if g.disagrees), key=lambda g: -abs(g.difference)))

    @property
    def only_left(self) -> tuple[Group, ...]:
        return tuple(g for g in self.groups if g.left_rows and not g.right_rows)

    @property
    def only_right(self) -> tuple[Group, ...]:
        return tuple(g for g in self.groups if g.right_rows and not g.left_rows)

    @property
    def located(self) -> Decimal:
        """The part of the difference that sits on a key both sides stated."""
        return quantise(sum((g.difference for g in self.disagreeing), ZERO))

    @property
    def unaligned(self) -> Decimal:
        """The part that does not, which is not the same as a difference."""
        left = sum((g.left for g in self.only_left), ZERO) + self.left_unkeyed
        right = sum((g.right for g in self.only_right), ZERO) + self.right_unkeyed
        return quantise(left - right)

    @property
    def total(self) -> Decimal:
        """Both parts. Equal to the comparison's raw difference, always."""
        return quantise(self.located + self.unaligned)

    @property
    def placed(self) -> int:
        """Rows this alignment could put a key on, both sides together."""
        return sum(g.left_rows + g.right_rows for g in self.groups)

    @property
    def unplaced(self) -> int:
        return self.left_unkeyed_rows + self.right_unkeyed_rows

    @property
    def speaks(self) -> bool:
        """Whether the alignment placed enough of the population to be read.

        A partition that placed a handful of rows and found a difference on one
        of them has found something about those rows and nothing about the
        comparison, and presenting it beside a residual it cannot account for
        would read as an answer. Half is the line: below it the alignment is
        reported as not made rather than as a result.
        """
        total = self.placed + self.unplaced
        return bool(total) and self.placed * 2 >= total


def partition(left: list[Keyed], right: list[Keyed], *, key_label: str) -> Partition:
    """Two populations put side by side on a key each of them states.

    Grouped rather than matched one to one, because the same goods are routinely
    written as one document on one side and several on the other - ten customs
    declarations against three invoices - and a matcher insisting on pairs would
    report ten unmatched rows where grouping reports one key that agrees.
    """
    sides: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO, ZERO])
    unkeyed = [ZERO, ZERO, 0, 0]

    for index, rows in ((0, left), (1, right)):
        for key, value in rows:
            amount = value or ZERO
            if key is None:
                unkeyed[index] += amount
                unkeyed[2 + index] += 1
                continue
            sides[key][index] += amount
            sides[key][2 + index] += 1

    groups = tuple(
        Group(
            key=key,
            left=quantise(totals[0]),
            right=quantise(totals[1]),
            left_rows=int(totals[2]),
            right_rows=int(totals[3]),
        )
        for key, totals in sorted(sides.items())
    )
    return Partition(
        key_label=key_label,
        groups=groups,
        left_unkeyed=quantise(unkeyed[0]),
        right_unkeyed=quantise(unkeyed[1]),
        left_unkeyed_rows=int(unkeyed[2]),
        right_unkeyed_rows=int(unkeyed[3]),
    )


def quantity_key(value: Decimal | None) -> str | None:
    """How much was supplied, as a key. None where the file did not say.

    Normalised through the Decimal rather than through its text, so a file
    writing 26.125 and one writing 26.1250 are the same shipment. A zero is a
    stated quantity and keys like any other; it is absence that is not.

    Written out in full rather than as the Decimal says it. ``normalize`` turns
    a round number into an exponent - twenty tonnes becomes ``2E+1`` - and this
    key is read by a person as well as grouped on.
    """
    if value is None:
        return None
    return format(value.normalize(), "f")
