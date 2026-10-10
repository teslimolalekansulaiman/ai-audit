"""Who each purchase was bought from, and whether that supplier sells from abroad.

A customs declaration is the authority's record that goods crossed the border,
and the purchase that bought them is somewhere on the taxpayer's purchase
records - or nowhere, which is the question worth asking. Looking for it among
every line on the records would put a declaration beside the rent and the
milestone billings of a contractor down the road, so the lines are narrowed
first to the ones bought from abroad.

Which those are is not something the columns settle, and this module does not
try. A supplier abroad may sell services, which cross no border a declaration
records; a supplier in the Kingdom may invoice in dollars, and charges the
Kingdom's VAT on every line when it does. Where the supplier is, the currency,
the VAT charged and what the lines describe are read together, by the model,
and an auditor agrees or corrects what it proposes. A list of words standing
in for that read English descriptions only and decided a line was an import on
the word "shipment".

So the module does the two parts that are structure:

    who a line was bought from    the name it states, or its tax number where
                                  it names nobody - the same key on every file
    what the records say          counted per supplier: the lines, where the
                                  file says they are, their currencies, how many
                                  were charged VAT and at what rate, what they
                                  describe, and what they come to

and reads the answer back by the key it was stored under. A line whose supplier
nobody has agreed is not an import and not a home purchase: it is unread, and
everything that looks for imports says how much of the records it could not
look at.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..domain.exchange import currency_code
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind
from ..investigation.questions import IMPORT_SUPPLIER_QUESTION_KEY
from .populations import PURCHASE_POPULATIONS

#: The purchase records a supplier is read from: every purchase file the case
#: can hold except one that is a filtered copy of another. The taxpayer's own
#: import listing is the register's imports by construction, and reading it
#: beside the register would put every import on the records twice.
RECORDS: tuple[DatasetKind, ...] = tuple(
    population.dataset for population in PURCHASE_POPULATIONS if population.copy_of is None
)

#: How many of a supplier's distinct descriptions go with it, most frequent
#: first. Enough to say what it sells; a supplier with four hundred lines of
#: one kind is described as well by eight of them.
DESCRIPTIONS_SHOWN = 8


def wording(name: object, tax_id: object) -> str:
    """What a supplier is filed under: the name the line states, as written.

    Its tax number where the line names nobody, so a register that identifies
    its suppliers by number alone is still read supplier by supplier. Empty
    where the line states neither, which is a line nothing can be said about.
    """
    named = " ".join(str(name or "").split())
    if named:
        return named
    number = "".join(str(tax_id or "").split())
    return f"Tax number {number}" if number else ""


def _fingerprint(said: str) -> str:
    """The reading store's own fingerprint, so a reading is found by the key it was written with.

    Imported where it is used, as :meth:`RuleContext.reading` imports it: the
    store's module reaches the AI layer, which reaches the rules, so a
    module-level import here closes a circle for whoever imports the store first.
    """
    from ..investigation.receipts import fingerprint

    return fingerprint(said)


def key_of(name: object, tax_id: object) -> str:
    """The key a supplier's reading is stored under."""
    return _fingerprint(wording(name, tax_id))


class Standing(StrEnum):
    """What a purchase line is, once its supplier has been read."""

    #: Bought from a supplier agreed to sell the taxpayer goods from abroad.
    IMPORTED = "IMPORTED"
    #: Bought from a supplier agreed not to: at home, or services from abroad.
    NOT_IMPORTED = "NOT_IMPORTED"
    #: Read, and nobody could tell.
    UNCLEAR = "UNCLEAR"
    #: Its supplier has no reading anybody agreed.
    UNREAD = "UNREAD"
    #: The line names no supplier, by name or by number.
    UNNAMED = "UNNAMED"

    @property
    def settled(self) -> bool:
        return self in (Standing.IMPORTED, Standing.NOT_IMPORTED)


def standing_of(read: object | None) -> Standing:
    """A stored reading, as what it says about the lines under it."""
    if read is None:
        return Standing.UNREAD
    label = getattr(read, "label", None)
    label = getattr(label, "value", label)
    if label == "ENGAGES":
        return Standing.IMPORTED
    if label in ("NOT_ENGAGED", "EXCLUDED"):
        return Standing.NOT_IMPORTED
    return Standing.UNCLEAR


def standing(ctx, row) -> Standing:
    """What one purchase line is, on the readings this context was given.

    Through :meth:`RuleContext.reading`, so a line placed on a reading nobody
    agreed is recorded as resting on one - the same as every other reading a
    check takes.
    """
    said = wording(row.counterparty_name, row.counterparty_tax_id)
    if not said:
        return Standing.UNNAMED
    return standing_of(ctx.reading(IMPORT_SUPPLIER_QUESTION_KEY, said))


@dataclass(frozen=True, slots=True)
class Supplier:
    """One supplier on the purchase records, and what the records say about it.

    Every figure is counted here, from the lines, and nothing is inferred: a
    country is what a column states, a rate is VAT over the net on the line.
    The reading is made of these and of nothing else.
    """

    key: str
    #: The name as the first line states it, or its tax number.
    name: str
    lines: int
    #: Where its lines are, by file, in the order the files are read.
    documents: tuple[tuple[DatasetKind, int], ...]
    tax_numbers: tuple[str, ...]
    #: The countries the lines state, most lines first, and how many state none.
    countries: tuple[tuple[str, int], ...]
    country_unstated: int
    currencies: tuple[tuple[str, int], ...]
    currency_unstated: int
    #: Lines stating VAT above nil, lines stating nil, and lines stating none.
    charging: int
    not_charging: int
    vat_unstated: int
    #: The rates the charging lines come to, VAT over net, as percentages.
    rates: tuple[tuple[str, int], ...]
    net: Decimal
    vat: Decimal
    first: date | None
    last: date | None
    #: What its lines describe, distinct, most lines first; and how many more.
    descriptions: tuple[tuple[str, int], ...]
    more_descriptions: int


def _rate(row: object) -> str | None:
    net = getattr(row, "amount_excl_vat", None)
    vat = getattr(row, "vat_charged", None)
    if net is None or vat is None or net == ZERO or vat <= ZERO:
        return None
    return f"{(vat / net * 100).quantize(Decimal('0.01'))}%"


def _counted(values: Iterable[str]) -> tuple[tuple[str, int], ...]:
    """Each distinct value and how many lines state it: most first, ties in file order."""
    counts = Counter(values)
    order = {value: index for index, value in enumerate(counts)}
    return tuple(sorted(counts.items(), key=lambda item: (-item[1], order[item[0]])))


def suppliers(records: Iterable[tuple[DatasetKind, Sequence[object]]]) -> tuple[list[Supplier], int]:
    """Every supplier on the purchase records, first seen first; and the lines naming nobody.

    ``records`` is each file with its lines, stored rows or rule views alike -
    the attributes read are the same on both.
    """
    grouped: dict[str, list[tuple[DatasetKind, object]]] = {}
    names: dict[str, str] = {}
    unnamed = 0
    for kind, rows in records:
        for row in rows:
            said = wording(getattr(row, "counterparty_name", None), getattr(row, "counterparty_tax_id", None))
            if not said:
                unnamed += 1
                continue
            key = _fingerprint(said)
            grouped.setdefault(key, []).append((kind, row))
            names.setdefault(key, said)

    found: list[Supplier] = []
    for key, placed in grouped.items():
        rows = [row for _, row in placed]
        stated_countries = _all_stated(rows, "counterparty_country")
        stated_currencies = [currency_code(stated) for stated in _all_stated(rows, "invoice_currency")]
        vat = [getattr(row, "vat_charged", None) for row in rows]
        dates = [d for row in rows if (d := getattr(row, "invoice_date", None)) is not None]
        described = _counted(_all_stated(rows, "description"))
        found.append(
            Supplier(
                key=key,
                name=names[key],
                lines=len(rows),
                documents=tuple(Counter(kind for kind, _ in placed).items()),
                tax_numbers=tuple(dict.fromkeys(_all_stated(rows, "counterparty_tax_id"))),
                countries=_counted(stated_countries),
                country_unstated=len(rows) - len(stated_countries),
                currencies=_counted(stated_currencies),
                currency_unstated=len(rows) - len(stated_currencies),
                charging=sum(1 for figure in vat if figure is not None and figure > ZERO),
                not_charging=sum(1 for figure in vat if figure is not None and figure <= ZERO),
                vat_unstated=sum(1 for figure in vat if figure is None),
                rates=_counted(rate for row in rows if (rate := _rate(row)) is not None),
                net=quantise(sum((getattr(row, "amount_excl_vat", None) or ZERO for row in rows), ZERO)),
                vat=quantise(sum((figure or ZERO for figure in vat), ZERO)),
                first=min(dates) if dates else None,
                last=max(dates) if dates else None,
                descriptions=described[:DESCRIPTIONS_SHOWN],
                more_descriptions=max(0, len(described) - DESCRIPTIONS_SHOWN),
            )
        )
    return found, unnamed


def _said(row: object, name: str) -> str:
    """A text column as the line states it, its runs of space closed up."""
    return " ".join(str(getattr(row, name, None) or "").split())


def _all_stated(rows: Sequence[object], name: str) -> list[str]:
    """What each line states in one column, leaving out the lines stating nothing."""
    return [said for row in rows if (said := _said(row, name))]


__all__ = [
    "DESCRIPTIONS_SHOWN",
    "RECORDS",
    "Standing",
    "Supplier",
    "key_of",
    "standing",
    "standing_of",
    "suppliers",
    "wording",
]
