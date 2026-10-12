"""Each customs declaration, looked for among the purchases that should record it.

The comparison this replaces put the whole purchase register against the
declarations' total. A register holds what was bought at home as well, so it
stood above the declarations on every case and said nothing: a project company's
185 million of domestic purchases against one declaration of 540,847.53 read as
a difference of 184.8 million in the direction that is not a question, and the
declaration nobody had recorded at all was inside that figure, invisible.

So a declaration is looked for, one at a time, among the purchases bought from
suppliers the auditor agreed sell the taxpayer goods from abroad - see
:mod:`app.rules.suppliers` for why that is a reading and not a column. It is
tied to a purchase two ways, and each says which:

    by its number    a document number one file states and the other carries:
                     the declaration's own on the purchase, or the purchase's
                     invoice number on the declaration
    by its value     an import purchase stating the same value, to the
                     tolerance a comparison allows, nearest in date

What is not tied is one of three things, and they are kept apart because they
ask different things of the auditor:

    not tied         import purchases are left that nothing ties to anything.
                     Customs assesses a value that includes freight and
                     insurance to the border, an invoice states what the
                     supplier charged, one invoice may clear in several
                     shipments and one shipment may carry several invoices -
                     so any of them could be its record, and which is for the
                     auditor or for the clearance documents that name them
    not yet          no import purchase is left, and purchases whose supplier
                     nobody has placed could be its record. Place them and
                     it concludes either way
    no purchase      every purchase on the records is placed, and none is left
    record           that could be it - on a case whose records hold no import
                     purchase at all, every declaration. The question this
                     comparison exists to ask, and its value is the residual

Nothing is paired by the calendar or by a nearby figure. A pairing nobody can
state a reason for would put a seventy-thousand riyal shipment beside a twelve
hundred riyal invoice and call it found; the purchases that could be a
declaration's record are listed beside it instead, nearest in date first, and
the comparison does not conclude while they stand. The value of what is open is
the width of the band, never part of the residual.

The other direction is reported beside it and never netted against it: import
purchases no declaration was tied to, which - where every declaration was tied
- are goods bought from abroad that nothing on the case shows crossing the
border.

Nothing here reads a description for what it means. A description is searched
only for a document number, which is structure.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, ReconciliationKind
from ..investigation.questions import IMPORT_SUPPLIER_QUESTION_KEY
from .import_regime import ImportRegime, import_regime
from .populations import population_of
from .recon_catalogue import Asks
from .reconciliation import Bridge
from .registry import CustomsLineView, CustomsView, RowView, RuleContext
from .suppliers import RECORDS, Standing, key_of, standing
from .unsettled import Unsettled

#: The shortest document number that ties two documents. A number of four
#: characters appears by coincidence in dates, quantities and other numbers on
#: a line; one of five or more, carrying a digit, is a reference.
MIN_REFERENCE = 5

#: How many purchases are listed beside a declaration that is not tied.
CANDIDATES = 3

#: How many declarations, and how many purchases, a card lists by name. The
#: rest are counted in the figures and the sentence.
LISTED = 25

#: Runs of letters and digits, in any script.
_RUN = re.compile(r"[^\W_]+", re.UNICODE)


class Found(StrEnum):
    """How a declaration was found on the purchase records, or why it was not."""

    BY_REFERENCE = "BY_REFERENCE"
    BY_VALUE = "BY_VALUE"
    NOT_TIED = "NOT_TIED"
    NOT_YET = "NOT_YET"
    NO_RECORD = "NO_RECORD"

    @property
    def tied(self) -> bool:
        return self in (Found.BY_REFERENCE, Found.BY_VALUE)

    @property
    def open(self) -> bool:
        """Neither tied nor established as unrecorded: the answer waits on something."""
        return self in (Found.NOT_TIED, Found.NOT_YET)


#: How each outcome is named on the screen and in a sentence.
FOUND_LABELS: dict[Found, str] = {
    Found.BY_REFERENCE: "Found by a document number both files state",
    Found.BY_VALUE: "Found at the same value",
    Found.NOT_TIED: "Not tied: import purchases are left that could be its record",
    Found.NOT_YET: "Not found yet: purchases nobody has placed could be its record",
    Found.NO_RECORD: "No purchase record",
}

#: Worst first: what is a question, then what is open, then what was found.
_ORDER = (Found.NO_RECORD, Found.NOT_YET, Found.NOT_TIED, Found.BY_VALUE, Found.BY_REFERENCE)


@dataclass(frozen=True, slots=True)
class Declaration:
    """One customs declaration: its lines, and what they come to."""

    reference: str
    lines: tuple[CustomsLineView, ...]
    cleared: date | None
    #: The value customs assessed, summed over the declaration's lines.
    value: Decimal
    #: Whether any line states no value at all, so the sum is short of it.
    value_unstated: bool
    #: Whether any line's value was derived from the VAT due at the standard rate.
    value_derived: bool
    #: The VAT on it: collected at the border, or due and deferred to the return.
    vat_due: Decimal | None
    deferred: bool
    origins: tuple[str, ...]

    @property
    def numbers(self) -> set[str]:
        """The document numbers it can be found by: its own."""
        return {
            number
            for line in self.lines
            for stated in (line.declaration_number, line.provisional_number)
            if (number := reference(stated)) is not None
        }

    @property
    def cites(self) -> set[str]:
        """The document numbers its descriptions carry, which may be an invoice's."""
        return numbers_in(line.description for line in self.lines)


@dataclass(frozen=True, slots=True)
class Purchase:
    """One purchase on the records: an invoice, or a line where the file numbers none."""

    document: DatasetKind
    supplier: str
    reference: str
    rows: tuple[RowView, ...]
    standing: Standing

    @property
    def dated(self) -> date | None:
        dates = [row.invoice_date for row in self.rows if row.invoice_date is not None]
        return min(dates) if dates else None

    @property
    def amount(self) -> Decimal:
        return quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in self.rows), ZERO))

    @property
    def currencies(self) -> tuple[str, ...]:
        return _stated(row.invoice_currency for row in self.rows)

    @property
    def countries(self) -> tuple[str, ...]:
        return _stated(row.counterparty_country for row in self.rows)

    @property
    def numbers(self) -> set[str]:
        """Its own invoice numbers."""
        return {number for row in self.rows if (number := reference(row.invoice_number)) is not None}

    @property
    def cites(self) -> set[str]:
        """Every document number its lines carry: invoice numbers, and any in a description."""
        return numbers_in(row.invoice_number for row in self.rows) | numbers_in(
            row.description for row in self.rows
        )


@dataclass(frozen=True, slots=True)
class Traced:
    """One declaration, how it was found, and what it was found against or could be."""

    declaration: Declaration
    found: Found
    purchases: tuple[Purchase, ...] = ()


@dataclass(slots=True)
class Matching:
    """Every declaration looked for, and what the records held for them."""

    declarations: list[Traced] = field(default_factory=list)
    #: Import purchases nothing tied to a declaration.
    untied: list[Purchase] = field(default_factory=list)
    #: Purchases whose supplier nobody has placed.
    unplaced: list[Purchase] = field(default_factory=list)
    #: Lines on the records by what their supplier was read as, overall and by file.
    lines: dict[Standing, int] = field(default_factory=dict)
    by_document: dict[DatasetKind, dict[Standing, int]] = field(default_factory=dict)
    suppliers: int = 0

    def value_of(self, *found: Found) -> Decimal:
        return quantise(sum((t.declaration.value for t in self.declarations if t.found in found), ZERO))

    def vat_of(self, *found: Found) -> Decimal:
        return quantise(
            sum((t.declaration.vat_due or ZERO for t in self.declarations if t.found in found), ZERO)
        )

    def count_of(self, *found: Found) -> int:
        return sum(1 for t in self.declarations if t.found in found)

    @property
    def declared(self) -> Decimal:
        return quantise(sum((t.declaration.value for t in self.declarations), ZERO))

    @property
    def untied_value(self) -> Decimal:
        return quantise(sum((purchase.amount for purchase in self.untied), ZERO))

    @property
    def unplaced_value(self) -> Decimal:
        return quantise(sum((purchase.amount for purchase in self.unplaced), ZERO))

    @property
    def unrecorded(self) -> list[Purchase]:
        """Import purchases with no declaration on the case: untied, with nothing left they could be."""
        return [] if self.count_of(Found.NOT_TIED) else list(self.untied)


def reference(stated: object) -> str | None:
    """A document number in the form two files are compared in, where it is long enough to be one.

    Its punctuation removed, so "AA/2025/00003" and "AA-2025-00003" are one
    number, and its case folded.
    """
    squeezed = "".join(_RUN.findall(str(stated or ""))).casefold()
    if len(squeezed) < MIN_REFERENCE or not any(ch.isdigit() for ch in squeezed):
        return None
    return squeezed


def numbers_in(texts: Iterable[object]) -> set[str]:
    """Every document number a piece of text carries.

    Each word with its punctuation removed - "CI-77001" is one number - and
    each run of letters or digits within a word, so a number written inside a
    longer token is still found. The whole text is never squeezed into one:
    that would make a number out of a sentence.
    """
    found: set[str] = set()
    for text in texts:
        for word in str(text or "").split():
            if (number := reference(word)) is not None:
                found.add(number)
            for run in _RUN.findall(word):
                if (number := reference(run)) is not None:
                    found.add(number)
    return found


def declarations(view: CustomsView) -> list[Declaration]:
    """The declarations an import register states, each once, in the order the file states them.

    A declaration of several items is several lines under one number. A line
    stating no number is a declaration of its own: nothing says what it shares.
    """
    grouped: dict[str, list[CustomsLineView]] = {}
    for line in view.lines:
        number = (line.declaration_number or line.provisional_number or "").strip()
        grouped.setdefault(number or f"row {line.row_number}", []).append(line)

    found: list[Declaration] = []
    for named, lines in grouped.items():
        regimes = [import_regime(line) for line in lines]
        vat = [
            line.import_vat if regime is ImportRegime.PAID else line.expected_vat
            for line, regime in zip(lines, regimes, strict=True)
        ]
        stated_vat = [figure for figure in vat if figure is not None]
        dates = [line.declaration_date for line in lines if line.declaration_date is not None]
        found.append(
            Declaration(
                reference=named,
                lines=tuple(lines),
                cleared=min(dates) if dates else None,
                value=quantise(sum((line.customs_value or ZERO for line in lines), ZERO)),
                value_unstated=any(line.customs_value is None for line in lines),
                value_derived=any(line.value_derived for line in lines),
                vat_due=quantise(sum(stated_vat, ZERO)) if stated_vat else None,
                deferred=any(regime is ImportRegime.DEFERRED for regime in regimes),
                origins=_stated(line.origin_country for line in lines),
            )
        )
    return found


def records(ctx: RuleContext) -> list[tuple[DatasetKind, list[RowView]]]:
    """The purchase records this case holds, each with its lines."""
    found = []
    for kind in RECORDS:
        view = ctx.register(kind)
        if view is not None:
            found.append((kind, list(view.rows)))
    return found


def _suppliers_on(held: Iterable[tuple[DatasetKind, Sequence[RowView]]]) -> set[str]:
    """The suppliers the records name, by the key their readings are stored under."""
    keys = (key_of(row.counterparty_name, row.counterparty_tax_id) for _, rows in held for row in rows)
    return {key for key in keys if key}


def answered(ctx: RuleContext) -> bool:
    """Whether any supplier on this case's records has a reading the context may work from.

    Read straight from the context rather than through :meth:`RuleContext.reading`:
    this decides which comparison to draw, and is not a reading any check rests on.
    """
    held = ctx.receipt_readings.get(IMPORT_SUPPLIER_QUESTION_KEY, {})
    return any(key in held for key in _suppliers_on(records(ctx)))


def _purchases(ctx: RuleContext, held: Sequence[tuple[DatasetKind, Sequence[RowView]]]) -> list[Purchase]:
    """The records as purchases: a supplier's lines under one invoice number are one purchase.

    Placed once per purchase, so a supplier's reading is taken once for each
    invoice rather than once for each line of it.
    """
    grouped: dict[tuple[DatasetKind, str, str], list[RowView]] = {}
    for kind, rows in held:
        for row in rows:
            supplier = key_of(row.counterparty_name, row.counterparty_tax_id)
            number = " ".join((row.invoice_number or "").split()).casefold()
            grouped.setdefault((kind, supplier, number or f"row {row.row_number}"), []).append(row)
    found = []
    for (kind, _, _), rows in grouped.items():
        first = rows[0]
        found.append(
            Purchase(
                document=kind,
                supplier=(first.counterparty_name or "").strip() or (first.counterparty_tax_id or "").strip(),
                reference=first.reference,
                rows=tuple(rows),
                standing=standing(ctx, first),
            )
        )
    return found


def _days(one: date | None, other: date | None) -> int:
    """How far apart two dates are, with an undated document placed after every dated one."""
    if one is None or other is None:
        return 10**6
    return abs((one - other).days)


def _nearest(purchases: Sequence[Purchase], declaration: Declaration) -> tuple[Purchase, ...]:
    """The purchases nearest a declaration in date, which it is listed beside."""
    by_date = sorted(purchases, key=lambda purchase: _days(purchase.dated, declaration.cleared))
    return tuple(by_date[:CANDIDATES])


def match(ctx: RuleContext, view: CustomsView) -> Matching:
    """Every declaration on the import register, looked for on the purchase records."""
    held = records(ctx)
    purchases = _purchases(ctx, held)
    matching = Matching(suppliers=len(_suppliers_on(held)))
    for kind, _ in held:
        counts = {placed: 0 for placed in Standing}
        for purchase in purchases:
            if purchase.document is kind:
                counts[purchase.standing] += len(purchase.rows)
        matching.by_document[kind] = counts
    matching.lines = {
        placed: sum(counts[placed] for counts in matching.by_document.values()) for placed in Standing
    }

    imports = [purchase for purchase in purchases if purchase.standing is Standing.IMPORTED]
    unplaced = [purchase for purchase in purchases if not purchase.standing.settled]
    used: set[int] = set()
    traced: dict[int, Traced] = {}
    ordered = declarations(view)

    # By a number both files state. Every purchase citing the declaration is
    # its record - an invoice per item is still one shipment.
    for index, declaration in enumerate(ordered):
        own, cited = declaration.numbers, declaration.cites
        tied = [
            at
            for at, purchase in enumerate(imports)
            if at not in used and (own & purchase.cites or purchase.numbers & cited)
        ]
        if tied:
            used.update(tied)
            traced[index] = Traced(declaration, Found.BY_REFERENCE, tuple(imports[at] for at in tied))

    # By the same value, nearest in date first.
    left = sorted(
        (index for index in range(len(ordered)) if index not in traced),
        key=lambda index: (ordered[index].cleared is None, ordered[index].cleared or date.min, index),
    )
    for index in left:
        declaration = ordered[index]
        if not declaration.value:
            continue
        agreeing = [
            at
            for at, purchase in enumerate(imports)
            if at not in used and ctx.tolerance.within_aggregate(purchase.amount - declaration.value)
        ]
        if agreeing:
            at = min(agreeing, key=lambda at: _days(imports[at].dated, declaration.cleared))
            used.add(at)
            traced[index] = Traced(declaration, Found.BY_VALUE, (imports[at],))

    untied = [imports[at] for at in range(len(imports)) if at not in used]
    for index, declaration in enumerate(ordered):
        if index in traced:
            continue
        if untied:
            traced[index] = Traced(declaration, Found.NOT_TIED, _nearest(untied, declaration))
        elif unplaced:
            traced[index] = Traced(declaration, Found.NOT_YET, _nearest(unplaced, declaration))
        else:
            traced[index] = Traced(declaration, Found.NO_RECORD)

    matching.declarations = [traced[index] for index in range(len(ordered))]
    matching.untied = untied
    matching.unplaced = unplaced
    return matching


# ------------------------------------------------------------------ the card
def _money(value: Decimal | None) -> str:
    return f"{value:,}" if value is not None else ""


def _file(kind: DatasetKind) -> str:
    population = population_of(kind)
    return population.label if population is not None else kind.value.replace("_", " ").lower()


def _counts_out(counts: dict[Standing, int]) -> dict[str, int]:
    """Lines by standing, under the names a screen reads them by."""
    return {placed.value.lower(): counts.get(placed, 0) for placed in Standing}


def _purchase_out(purchase: Purchase) -> dict:
    return {
        "document": purchase.document.value,
        "file": _file(purchase.document),
        "supplier": purchase.supplier,
        "reference": purchase.reference,
        "dated": purchase.dated.isoformat() if purchase.dated else None,
        "amount": str(purchase.amount),
        "currencies": list(purchase.currencies),
        "countries": list(purchase.countries),
        "lines": len(purchase.rows),
        "standing": purchase.standing.value,
    }


def _declaration_out(traced: Traced) -> dict:
    declaration = traced.declaration
    return {
        "reference": declaration.reference,
        "cleared": declaration.cleared.isoformat() if declaration.cleared else None,
        "value": str(declaration.value),
        "value_derived": declaration.value_derived,
        "value_unstated": declaration.value_unstated,
        "vat_due": str(declaration.vat_due) if declaration.vat_due is not None else None,
        "deferred": declaration.deferred,
        "origins": list(declaration.origins),
        "found": traced.found.value,
        "says": FOUND_LABELS[traced.found],
        "purchases": [_purchase_out(purchase) for purchase in traced.purchases],
    }


def _the_records(matching: Matching) -> str:
    """What the records hold: how many lines were bought from abroad, file by file."""
    total = sum(matching.lines.values())
    imported = matching.lines.get(Standing.IMPORTED, 0)
    unplaced = total - imported - matching.lines.get(Standing.NOT_IMPORTED, 0)
    by_file = "; ".join(
        f"{counts.get(Standing.IMPORTED, 0)} of {sum(counts.values())} on {_file(kind)}"
        for kind, counts in matching.by_document.items()
    )
    said = (
        f"{imported} of the {total} line(s) on the purchase records, from {matching.suppliers} "
        f"supplier(s), are bought from a supplier agreed to sell goods from abroad ({by_file})."
    )
    if unplaced:
        said += f" {unplaced} line(s) are from suppliers nobody has placed either way."
    elif not imported:
        said += " Every line is placed: bought at home, or a service."
    return said


def _one(declaration: Declaration) -> str:
    cleared = f", cleared {declaration.cleared.isoformat()}" if declaration.cleared else ""
    vat = ""
    if declaration.vat_due is not None:
        how = "due and deferred to the return" if declaration.deferred else "paid at the border"
        vat = f" with {_money(declaration.vat_due)} of VAT {how}"
    worth = (
        "at a value the file does not state"
        if declaration.value_unstated and not declaration.value
        else f"at {_money(declaration.value)}"
    )
    return f"Declaration {declaration.reference}{cleared}, {worth}{vat}"


def _the_declarations(matching: Matching) -> list[str]:
    said: list[str] = []
    unrecorded = [t.declaration for t in matching.declarations if t.found is Found.NO_RECORD]
    if len(unrecorded) == 1:
        said.append(f"{_one(unrecorded[0])}, has no purchase record.")
    elif unrecorded:
        named = ", ".join(declaration.reference for declaration in unrecorded[:LISTED])
        more = f" and {len(unrecorded) - LISTED} more" if len(unrecorded) > LISTED else ""
        value, vat = matching.value_of(Found.NO_RECORD), matching.vat_of(Found.NO_RECORD)
        said.append(
            f"{len(unrecorded)} declarations at {_money(value)}, with {_money(vat)} of VAT on them, have "
            f"no purchase record: {named}{more}."
        )
    if count := matching.count_of(Found.NOT_TIED):
        said.append(
            f"{count} declaration(s) at {_money(matching.value_of(Found.NOT_TIED))} are not tied to a "
            f"purchase, and {len(matching.untied)} import purchase(s) at {_money(matching.untied_value)} "
            "are not tied to a declaration: neither file states a number the other carries, and no value "
            "agrees. Which records which is not established, so neither is called unrecorded."
        )
    if count := matching.count_of(Found.NOT_YET):
        said.append(
            f"{count} declaration(s) at {_money(matching.value_of(Found.NOT_YET))} were not found among "
            f"the purchases agreed as bought from abroad, and {_money(matching.unplaced_value)} of "
            "purchases from suppliers nobody has placed could be their record. They are not called "
            "unrecorded until those suppliers are placed."
        )
    tied = [
        f"{matching.count_of(how)} {phrase}"
        for how, phrase in (
            (Found.BY_REFERENCE, "by a document number both state"),
            (Found.BY_VALUE, "at the same value"),
        )
        if matching.count_of(how)
    ]
    if tied:
        said.append(f"Found on the purchase records: {'; '.join(tied)}.")
    if matching.unrecorded:
        said.append(
            f"The other way: {len(matching.unrecorded)} import purchase(s) at "
            f"{_money(quantise(sum((p.amount for p in matching.unrecorded), ZERO)))} have no declaration "
            "on the case."
        )
    return said


def _open_because(matching: Matching) -> str:
    """Why the comparison cannot conclude, where it cannot, in the words of what is open."""
    said = []
    if matching.count_of(Found.NOT_TIED):
        said.append(
            "Import purchases on the records are not tied to these declarations by a number either file "
            "states or by the same value, and customs assesses freight and insurance an invoice does not "
            "carry. Which purchase records which declaration is for you, or for the clearance documents "
            "that name the invoices."
        )
    if matching.count_of(Found.NOT_YET):
        said.append(
            "Purchases from suppliers nobody has placed could be the record of these declarations. Place "
            "the suppliers and it concludes either way."
        )
    return " ".join(said)


def bridge_for(ctx: RuleContext, view: CustomsView) -> Bridge:
    """The declarations against the purchases that record them, found one by one."""
    matching = match(ctx, view)
    tied = matching.value_of(Found.BY_REFERENCE, Found.BY_VALUE)
    open_value = matching.value_of(Found.NOT_TIED, Found.NOT_YET)
    count = len(matching.declarations)
    derived = sum(1 for t in matching.declarations if t.declaration.value_derived)
    unstated = sum(1 for t in matching.declarations if t.declaration.value_unstated)
    declared_source = f"Import register, {count} declaration(s), the value customs assessed"
    if derived:
        declared_source += f" - {derived} of them stating no value, theirs derived from the VAT due"
    if unstated:
        declared_source += f"; {unstated} stating no value at all, counted at nothing"
    reconstructed_source = (
        "The declarations found on the purchase records: "
        f"{matching.count_of(Found.BY_REFERENCE)} by a document number both state, "
        f"{matching.count_of(Found.BY_VALUE)} at the same value"
    )
    if open_value:
        reconstructed_source += (
            f"; and {matching.count_of(Found.NOT_TIED, Found.NOT_YET)} not yet established either way, "
            "counted here at the narrow end of the band"
        )
    bridge = Bridge(
        kind=ReconciliationKind.IMPORTS_VS_PURCHASES,
        label="Import declarations against the purchases that record them",
        declared=matching.declared,
        # The narrow end counts what is open as found; the band's wide end
        # takes it out. Neither is the residual on its own while it is open.
        reconstructed=quantise(tied + open_value),
        declared_source=declared_source,
        reconstructed_source=reconstructed_source,
        references=tuple(
            t.declaration.reference for t in matching.declarations if t.found is Found.NO_RECORD
        )[:LISTED],
        uncertain=open_value or None,
        sides=("Import declarations", "Found on the purchase records"),
        # Only one way: what was found cannot exceed what was declared.
        asks=Asks.FIRST_ABOVE,
        open_because=_open_because(matching),
    )
    ordered = sorted(matching.declarations, key=lambda t: _ORDER.index(t.found))
    bridge.position = {
        "title": "Each declaration, looked for on the purchase records",
        "counts": "declarations",
        "rows": [
            {
                "label": FOUND_LABELS[how],
                "lines": matching.count_of(how),
                "base": str(matching.value_of(how)),
                "tax": str(matching.vat_of(how)),
            }
            for how in _ORDER
            if matching.count_of(how)
        ],
        "reading": " ".join([_the_records(matching), *_the_declarations(matching)]),
        "matching": {
            "declarations": [_declaration_out(t) for t in ordered[:LISTED]],
            "more_declarations": max(0, len(ordered) - LISTED),
            "untied": [_purchase_out(purchase) for purchase in matching.untied[:LISTED]],
            "more_untied": max(0, len(matching.untied) - LISTED),
            "untied_value": str(matching.untied_value),
            # The other direction is established only where no declaration is
            # left open for the purchases to be.
            "unrecorded": bool(matching.unrecorded),
            "unplaced_value": str(matching.unplaced_value),
            "lines": _counts_out(matching.lines),
            "by_document": [
                {
                    "document": kind.value,
                    "file": _file(kind),
                    "lines": sum(counts.values()),
                    **_counts_out(counts),
                }
                for kind, counts in matching.by_document.items()
            ],
            "suppliers": matching.suppliers,
            "basis": (
                "supplier readings proposed and not yet agreed, on the auditor's decision to proceed on them"
                if ctx.on_proposals
                else "supplier readings the auditor agreed"
            ),
        },
    }
    return bridge


def held_for(ctx: RuleContext, view: CustomsView) -> dict:
    """Why the declarations were not looked for one by one, and what the proposals would show.

    Carried on the totals comparison that stands in for the matching while no
    supplier on the records has an answer anybody agreed. The proposals' figures
    are labelled as resting on them and conclude nothing.
    """
    suppliers = len(_suppliers_on(records(ctx)))
    held: dict = {
        "says": (
            "Each declaration is looked for among the purchases bought from suppliers you agree sell "
            f"the taxpayer goods from abroad, and none of the {suppliers} supplier(s) on the purchase "
            "records has been agreed yet. Until one is, the declarations are put against the whole "
            "purchase register - a total and not a match, because the register holds what was bought "
            "at home as well."
        ),
        "suppliers": suppliers,
    }
    proposals = ctx.proposed_readings.get(IMPORT_SUPPLIER_QUESTION_KEY) or {}
    if not proposals:
        return held
    on = replace(
        ctx,
        receipt_readings={**ctx.receipt_readings, IMPORT_SUPPLIER_QUESTION_KEY: proposals},
        unsettled=Unsettled(),
    )
    if not answered(on):
        return held
    matching = match(on, view)
    held["on_proposals"] = {
        "basis": "supplier readings proposed and not yet agreed",
        "reading": " ".join([_the_records(matching), *_the_declarations(matching)]),
        "no_record": matching.count_of(Found.NO_RECORD),
        "no_record_value": str(matching.value_of(Found.NO_RECORD)),
        "no_record_vat": str(matching.vat_of(Found.NO_RECORD)),
        "imported_lines": matching.lines.get(Standing.IMPORTED, 0),
        "lines": sum(matching.lines.values()),
    }
    return held


def _stated(values: Iterable[object]) -> tuple[str, ...]:
    """Each distinct value a column states, its spacing closed up."""
    return tuple(dict.fromkeys(said for value in values if (said := " ".join(str(value or "").split()))))


__all__ = [
    "CANDIDATES",
    "FOUND_LABELS",
    "LISTED",
    "MIN_REFERENCE",
    "Declaration",
    "Found",
    "Matching",
    "Purchase",
    "Traced",
    "answered",
    "bridge_for",
    "declarations",
    "held_for",
    "match",
    "numbers_in",
    "records",
    "reference",
]
