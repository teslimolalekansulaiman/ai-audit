"""The same purchase on more than one purchase file.

A purchase is declared in one box of the return, and the taxpayer sends the
evidence for the boxes in as many files: a purchase register, a listing of the
purchases they treated as exempt, one of those whose tax they account for
themselves, one of their imports. Each file was compared with its own box and
with nothing else, so a purchase on two of them was supported twice and no
comparison said so - and a line on both the exempt listing and the
reverse-charge listing is one purchase given two treatments that exclude each
other.

So every purchase file the case holds is put against every other in one pass,
on exact keys only: the supplier with the invoice number, or the supplier with
the date and the amount. Two lines stating different currencies are two
documents whatever their figures say. A purchase found on more than one file is
reported once, naming every file it is on - a line on three files is one
purchase, and three pairwise reports of it would read as three (CLAUDE.md,
rule 4).

What an overlap means is not decided here, because the figures cannot decide
it. A purchase belongs legitimately on two listings, or it was classified twice
under treatments that exclude each other, or one file is the supporting detail
of the other, or it was claimed twice. The treatment each file states for the
purchase is shown beside it and not judged. The import listing is a filtered
copy of the register by construction, so where the register is held the listing
is compared through it: a line on both is that listing doing its job.

Nothing near is matched. Two lines from one supplier a few days apart for the
same amount under different numbers may be one purchase or two, and treating
them as one would decide that two documents are the same document. Nor is a
description read: whether two lines describe the same thing is a question
about meaning (CLAUDE.md, rule 1).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..domain.exchange import currency_code
from ..domain.money import ZERO, quantise
from .populations import PurchasePopulation, Treatment, held, treatment_of
from .registry import RegisterView, RowView, RuleContext
from .transactions import normalise

#: The two keys, as the screen names them.
ON_THE_INVOICE = "invoice"
ON_THE_DATE_AND_AMOUNT = "dated"


@dataclass(frozen=True, slots=True)
class Sighting:
    """One purchase as one file states it: a line, or several on a file
    exported a line per item."""

    population: PurchasePopulation
    rows: tuple[RowView, ...]

    @property
    def amount(self) -> Decimal:
        return quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in self.rows), ZERO))

    @property
    def treatments(self) -> frozenset[Treatment | None]:
        """What this file says the purchase's treatment is.

        A listing says it by being the listing it is. A register says it line
        by line where it says it at all, and a line no word places is None -
        counted, not guessed.
        """
        if self.population.asserted_treatment is not None:
            return frozenset({self.population.asserted_treatment})
        return frozenset(treatment_of(row) for row in self.rows)

    @property
    def references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(row.reference for row in self.rows))


@dataclass(frozen=True, slots=True)
class Overlapping:
    """One purchase found on more than one file."""

    sightings: tuple[Sighting, ...]
    #: Which keys joined it across files: the invoice number, the date and the
    #: amount, or both.
    basis: frozenset[str]

    @property
    def counted_more_than_once(self) -> Decimal:
        """Everything beyond the largest single statement of it.

        Two files stating one purchase at 1,000 have stated 1,000 more than the
        purchase; a register carrying it as two items of 600 and 400 states it
        once, at 1,000.
        """
        amounts = [sighting.amount for sighting in self.sightings]
        return quantise(sum(amounts, ZERO) - max(amounts, key=abs))

    @property
    def files(self) -> tuple[PurchasePopulation, ...]:
        return tuple(sighting.population for sighting in self.sightings)

    @property
    def treatments_stated(self) -> frozenset[Treatment]:
        return frozenset(
            treatment for sighting in self.sightings for treatment in sighting.treatments if treatment
        )

    @property
    def treatments_differ(self) -> bool:
        """Whether the files state different treatments for it.

        Read off what each file says the treatment is, never off the figures,
        and not a conclusion: two treatments stated is the second of the four
        readings made visible, not chosen.
        """
        return len(self.treatments_stated) > 1

    @property
    def first(self) -> RowView:
        return self.sightings[0].rows[0]

    @property
    def supplier(self) -> str:
        row = self.first
        return (row.counterparty_name or row.counterparty_tax_id or "").strip()


@dataclass(frozen=True, slots=True)
class Overlap:
    """Every purchase file the case holds, put against every other."""

    #: The files compared, with their lines.
    compared: tuple[tuple[PurchasePopulation, RegisterView], ...]
    #: Files held and compared through another: a filtered copy of a register
    #: the case also holds.
    through: tuple[PurchasePopulation, ...]
    #: Files held whose lines mostly state no key, and which therefore took no
    #: part, as (file, lines keyed, lines held).
    set_aside: tuple[tuple[PurchasePopulation, int, int], ...]
    #: Lines on the compared files stating no key at all.
    unkeyed: int
    found: tuple[Overlapping, ...]

    @property
    def speaks(self) -> bool:
        """Whether two files took part, which is the least an overlap is between."""
        return len(self.compared) >= 2

    @property
    def lines(self) -> int:
        return sum(len(view.rows) for _, view in self.compared)

    @property
    def as_filed(self) -> Decimal:
        """The compared files' lines, each file in full."""
        return quantise(
            sum(
                (
                    row.contributes(row.amount_excl_vat) or ZERO
                    for _, view in self.compared
                    for row in view.rows
                ),
                ZERO,
            )
        )

    @property
    def counted_more_than_once(self) -> Decimal:
        return quantise(sum((purchase.counted_more_than_once for purchase in self.found), ZERO))


def _suppliers(row: RowView) -> tuple[str, ...]:
    """Every way this line names its supplier, each as it is compared.

    Both where both are stated: one file may name a supplier by registration
    number and another by name, and a line matching either is the same
    supplier's. Nothing is normalised beyond case and spacing - shortening a
    name would decide that two suppliers are one.
    """
    said = []
    number = (row.counterparty_tax_id or "").strip()
    if number:
        said.append(f"number:{number}")
    name = " ".join((row.counterparty_name or "").split()).casefold()
    if name:
        said.append(f"name:{name}")
    return tuple(said)


def _keys(row: RowView) -> list[tuple]:
    keys: list[tuple] = []
    reference = normalise(row.invoice_number)
    for supplier in _suppliers(row):
        if reference:
            keys.append((supplier, ON_THE_INVOICE, reference))
        if row.invoice_date is not None and row.amount_excl_vat is not None:
            keys.append((supplier, ON_THE_DATE_AND_AMOUNT, row.invoice_date, row.amount_excl_vat))
    return keys


def _by_currency(members: list[int], rows: list[RowView]) -> list[list[int]]:
    """Lines under one key, kept apart where they state different currencies.

    A currency stated on one side and not the other is no difference: a field
    absent from either side produces none. Where two are stated, a line stating
    neither cannot be placed with either, and stays with the others like it.
    """
    stated = {currency_code(rows[i].invoice_currency) for i in members} - {None}
    if len(stated) <= 1:
        return [members]
    groups: dict[str | None, list[int]] = defaultdict(list)
    for i in members:
        groups[currency_code(rows[i].invoice_currency)].append(i)
    return [group for group in groups.values() if len(group) > 1]


class _Joined:
    """Which lines are one purchase, joined key by key."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def join(self, members: Iterable[int]) -> None:
        members = list(members)
        root = self.find(members[0])
        for other in members[1:]:
            self._parent[self.find(other)] = root


def overlap(ctx: RuleContext) -> Overlap:
    """Every purchase file on the case against every other, in one pass."""
    holding = held(ctx)
    present = {population.dataset for population, _ in holding}
    through = tuple(
        population
        for population, _ in holding
        if population.copy_of is not None and population.copy_of in present
    )

    compared: list[tuple[PurchasePopulation, RegisterView]] = []
    set_aside: list[tuple[PurchasePopulation, int, int]] = []
    for population, view in holding:
        if population in through:
            continue
        keyed = sum(1 for row in view.rows if _keys(row))
        # Fewer than half the lines keyed and the file has not been looked at:
        # an overlap found on the rest would be real, but its absence would be
        # a pass over lines nobody compared.
        if not view.rows or keyed * 2 < len(view.rows):
            set_aside.append((population, keyed, len(view.rows)))
            continue
        compared.append((population, view))

    rows: list[RowView] = []
    owner: list[int] = []
    for index, (_, view) in enumerate(compared):
        for row in view.rows:
            rows.append(row)
            owner.append(index)

    under: dict[tuple, list[int]] = defaultdict(list)
    unkeyed = 0
    for i, row in enumerate(rows):
        keys = _keys(row)
        if not keys:
            unkeyed += 1
        for key in keys:
            under[key].append(i)

    joined = _Joined(len(rows))
    for members in under.values():
        if len({owner[i] for i in members}) < 2:
            # A key on one file only is that file's own business: a line per
            # item, or a repeat the duplicate checks ask about.
            continue
        for group in _by_currency(members, rows):
            joined.join(group)

    purchases: dict[int, list[int]] = defaultdict(list)
    for i in range(len(rows)):
        purchases[joined.find(i)].append(i)

    found: list[Overlapping] = []
    for members in purchases.values():
        files = sorted({owner[i] for i in members})
        if len(files) < 2:
            continue
        across: dict[tuple, set[int]] = defaultdict(set)
        for i in members:
            for key in _keys(rows[i]):
                across[key].add(owner[i])
        found.append(
            Overlapping(
                sightings=tuple(
                    Sighting(compared[f][0], tuple(rows[i] for i in members if owner[i] == f)) for f in files
                ),
                basis=frozenset(key[1] for key, where in across.items() if len(where) > 1),
            )
        )
    found.sort(key=lambda purchase: (-abs(purchase.counted_more_than_once), purchase.first.reference))
    return Overlap(
        compared=tuple(compared),
        through=through,
        set_aside=tuple(set_aside),
        unkeyed=unkeyed,
        found=tuple(found),
    )
