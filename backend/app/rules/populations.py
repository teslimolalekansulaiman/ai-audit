"""The purchase populations, and what may be asked of each.

A purchase is reported in one of five places on the return, and the taxpayer
sends the evidence for them in as many shapes: a purchase register, a listing of
the purchases they treated as exempt, a listing of those whose tax they account
for themselves, a listing of their imports. The rules were written for one of
them. Run over the others unchanged, a check about tax the supplier charged
reports every line of an exempt listing as a zero-VAT purchase - which is the
listing's definition, not a finding about it.

So each population is declared once, with what the document itself asserts about
every line on it, and the checks ask the declaration rather than the dataset's
name:

- ``asserted_treatment`` - the treatment the document states for every line by
  being the document it is. None for a register, which carries every treatment.
- ``supplier_charges_tax`` - whether a line of it carries tax the supplier
  charged. False on the exempt listing (there is none) and on the reverse-charge
  listing (the buyer accounts for it), and a check about supplier-charged tax
  declines there by name rather than reading the absence as a finding.
- ``tax_is_self_accounted`` - whether the buyer accounts for the tax.
- ``return_box`` - the one box the population is declared in, where it is one.
- ``copy_of`` - the register a listing is a filtered copy of by construction, so
  that a line on both is the listing doing its job rather than an overlap.

Within the register, lines are split by the treatment each one states, read
through the closed vocabulary the spec rules use - reverse charge first, because
the box-9 wording an accounting system writes into its tax code carries the
standard rate too. A line stating none, or one no word places, is in no treatment
and is counted as unplaced: the split declares its own incompleteness rather
than assuming the remainder is standard rated.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from ..investigation.enums import DatasetKind
from .registry import RegisterView, RowView, RuleContext


class Treatment(StrEnum):
    STANDARD = "STANDARD"
    ZERO_RATED = "ZERO_RATED"
    EXEMPT = "EXEMPT"
    REVERSE_CHARGE = "REVERSE_CHARGE"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


@dataclass(frozen=True, slots=True)
class PurchasePopulation:
    dataset: DatasetKind
    #: How a sentence names it.
    label: str
    asserted_treatment: Treatment | None
    supplier_charges_tax: bool
    tax_is_self_accounted: bool
    return_box: str | None = None
    copy_of: DatasetKind | None = None


PURCHASE_POPULATIONS: tuple[PurchasePopulation, ...] = (
    PurchasePopulation(
        DatasetKind.PURCHASE_REGISTER,
        "the purchase register",
        asserted_treatment=None,
        supplier_charges_tax=True,
        tax_is_self_accounted=False,
    ),
    PurchasePopulation(
        DatasetKind.EXEMPT_PURCHASES,
        "the exempt purchases listing",
        asserted_treatment=Treatment.EXEMPT,
        supplier_charges_tax=False,
        tax_is_self_accounted=False,
        return_box="exempt_purchases",
    ),
    PurchasePopulation(
        DatasetKind.REVERSE_CHARGE_PURCHASES,
        "the reverse-charge purchases listing",
        asserted_treatment=Treatment.REVERSE_CHARGE,
        supplier_charges_tax=False,
        tax_is_self_accounted=True,
        return_box="imports_reverse_charge",
    ),
    # The taxpayer's own list of what they imported. A filtered copy of the
    # register by construction - its comparison with the register is one of
    # containment - and its tax was paid or deferred at the border, so none of
    # it is tax a supplier charged.
    PurchasePopulation(
        DatasetKind.TAXPAYER_IMPORTS,
        "the taxpayer's import listing",
        asserted_treatment=None,
        supplier_charges_tax=False,
        tax_is_self_accounted=False,
        copy_of=DatasetKind.PURCHASE_REGISTER,
    ),
)

#: The files the taxpayer lists its own invoices in, and how a sentence names
#: each: the register datasets on the other side, which no purchase population
#: covers. Exports are issued from the sequence domestic sales use, and a
#: taxpayer may keep them in a schedule of their own.
SALES_POPULATIONS: tuple[tuple[DatasetKind, str], ...] = (
    (DatasetKind.SALES_REGISTER, "the sales register"),
    (DatasetKind.TAXPAYER_EXPORTS, "the export listing"),
)

SALES_SIDE: frozenset[DatasetKind] = frozenset(dataset for dataset, _ in SALES_POPULATIONS)

_BY_DATASET = {population.dataset: population for population in PURCHASE_POPULATIONS}


def population_of(dataset: DatasetKind) -> PurchasePopulation | None:
    return _BY_DATASET.get(dataset)


def file_name(dataset: DatasetKind) -> str:
    """A register dataset as a sentence names it, without its article."""
    named = dict(SALES_POPULATIONS).get(dataset)
    if named is None:
        population = population_of(dataset)
        named = population.label if population is not None else dataset.value.replace("_", " ").lower()
    return named.removeprefix("the ")


def numbered_with(dataset: DatasetKind, *, by_counterparty: bool = False) -> tuple[DatasetKind, ...]:
    """Every register dataset whose invoices share a numbering with this one's, itself first.

    An invoice number belongs to a numbering, not to a file, and a numbering can
    run through several files. Read one of them alone and every invoice another
    holds reads as a gap - which is how a chat answer reported five export
    numbers as possibly undeclared supplies when the sales register held all
    five. So whatever reads a numbering reads every file that carries it, and a
    number is absent only where none of them holds it.

    Which files those are follows from whose numbering it is, and from nothing
    about any one taxpayer:

    - The taxpayer numbers its own invoices once, whichever of its sales files
      lists them, so the sales side is one numbering.
    - A supplier numbers the invoices it issues, and its invoices to this
      taxpayer can sit in any of the purchase files - but only per supplier.
      Across suppliers, references share no numbering however alike their
      prefixes look, so read without the supplier a purchase file stands alone.
      A filtered copy of another file adds no invoice the other lacks, and is
      read only where it is the file asked about.
    """
    if dataset in SALES_SIDE:
        family: tuple[DatasetKind, ...] = tuple(kind for kind, _ in SALES_POPULATIONS)
    elif by_counterparty and population_of(dataset) is not None:
        family = tuple(
            population.dataset
            for population in PURCHASE_POPULATIONS
            if population.copy_of is None or population.dataset is dataset
        )
    else:
        return (dataset,)
    return (dataset, *(kind for kind in family if kind is not dataset))


def held(ctx: RuleContext) -> list[tuple[PurchasePopulation, RegisterView]]:
    """The purchase populations this case carries, in declaration order."""
    found = []
    for population in PURCHASE_POPULATIONS:
        view = ctx.register(population.dataset)
        if view is not None:
            found.append((population, view))
    return found


def treatment_of(row: RowView) -> Treatment | None:
    """The treatment a line states, or None where it states none a word places.

    Read from what the line says its treatment is, never from its figures or
    its description: a nil VAT figure is a zero-rated, an exempt and a
    reverse-charged line alike, and what the goods were is the investigator's.
    """
    from .spec_rules import support

    stated = (row.supply_category or "").strip()
    if not stated:
        return None
    if _says_reverse_charge(stated):
        return Treatment.REVERSE_CHARGE
    if support.is_exempt(stated):
        return Treatment.EXEMPT
    if support.is_out_of_scope(stated):
        return Treatment.OUT_OF_SCOPE
    if support.is_zero_rated(stated):
        return Treatment.ZERO_RATED
    if support.is_standard_rated(stated):
        return Treatment.STANDARD
    return None


@dataclass(frozen=True, slots=True)
class Split:
    """A register's lines by the treatment each states, and what none placed."""

    by_treatment: dict[Treatment, tuple[RowView, ...]]
    unplaced: tuple[RowView, ...]

    def of(self, treatment: Treatment) -> tuple[RowView, ...]:
        return self.by_treatment.get(treatment, ())


def split(rows: Iterable[RowView]) -> Split:
    placed: dict[Treatment, list[RowView]] = {}
    unplaced: list[RowView] = []
    for row in rows:
        treatment = treatment_of(row)
        if treatment is None:
            unplaced.append(row)
        else:
            placed.setdefault(treatment, []).append(row)
    return Split({key: tuple(value) for key, value in placed.items()}, tuple(unplaced))


#: The words that say a line's tax is accounted for by the buyer. The same list
#: the spec rules read from a line, kept here for the treatment a line states.
_REVERSE_CHARGE_WORDS = ("reverse charge", "reverse-charge", "rcm", "self-account", "الاحتساب العكسي")


def _says_reverse_charge(stated: str) -> bool:
    lowered = stated.lower()
    return any(
        re.search(rf"(?<![^\W\d_]){re.escape(word)}(?![^\W\d_])", lowered) for word in _REVERSE_CHARGE_WORDS
    )
