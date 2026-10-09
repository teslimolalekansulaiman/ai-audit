"""What a worksheet is, and which column is which, read where the headings cannot say.

The column vocabulary reads headings, and a heading is whatever the exporting
system wrote. Most files read on it alone and never reach this module. Two
kinds of file do not:

    what the sheet is       a purchase register whose export heads its
                            supplier column "customer" reads as sales by its
                            headings, while every line of it says "cash
                            purchases"
    which column is which   two columns headed as tax - "VAT on items" and
                            "VAT after discount" - where only one is the tax
                            the invoice charged

Both are questions about what the cells hold, which is comprehension and not a
list of words, so a model reads them. Everything it returns is then checked in
Python before any of it counts:

    a quote is in the cell it names     a reading of what the sheet is carries
                                        the cells it was read from; a quote not
                                        in its cell is discarded, and a reading
                                        left with none is discarded with it
    the kind is one of ours             and, for a table, one whose own reader
                                        finds its header row in this sheet
    a column is free and fits           not already holding another field, not
                                        given to two, and its cells the shape
                                        the field takes
    amounts add up                      a VAT column's rows come to a lawful
                                        rate of the net, and a gross column's
                                        to the net plus the VAT
    only an optional field is absent    a required column the model could not
                                        find is still asked about

No number comes back from the model and none is asked for. What it says is a
reading with a reason, recorded beside the sheet and shown there; whether it
counted is decided by the checks above, and the auditor can overrule either.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..domain.documents import ATTACHABLE_KINDS, DOCUMENT_KIND_LABELS, DocumentKind
from ..domain.money import STANDARD_RATES, ZERO_RATE, money
from ..ingest.canonical import TABULAR_KINDS, CanonicalField, FieldType, mappable_fields
from ..ingest.mapper import Mapping, find_header_row, fits, fold
from ..ingest.tabular import column_shapes
from ..ingest.workbook import is_blank_row
from .agents import SheetColumnsAgent, SheetKindAgent
from .parsing import parse_object

#: What each kind is, as the reader is told. The keys are the taxonomy's; the
#: words are a description of the document, never of any taxpayer's file.
#: A bank statement includes a listing of deposits, because that is where this
#: engine reads one: the deposit reconciliations run against the statement.
KIND_DESCRIPTIONS: dict[DocumentKind, str] = {
    DocumentKind.VAT_RETURN: (
        "the VAT return itself: numbered boxes of sales, purchases and tax for one period"
    ),
    DocumentKind.SALES_REGISTER: (
        "sales the taxpayer invoiced to customers, a line per invoice or invoice line, with the output VAT"
    ),
    DocumentKind.PURCHASE_REGISTER: (
        "purchases suppliers invoiced the taxpayer for, a line per invoice or invoice line, "
        "with the input VAT"
    ),
    DocumentKind.CUSTOMS_IMPORT: (
        "import declarations as customs recorded them: declaration numbers, customs values and the VAT due "
        "at the border"
    ),
    DocumentKind.CUSTOMS_EXPORT: "export declarations as customs recorded them",
    DocumentKind.TAXPAYER_IMPORTS: "the taxpayer's own list of what they imported",
    DocumentKind.TAXPAYER_EXPORTS: "the taxpayer's own list of what they exported",
    DocumentKind.EXEMPT_PURCHASES: (
        "the taxpayer's list of purchases they treat as exempt or outside the scope of VAT"
    ),
    DocumentKind.REVERSE_CHARGE_PURCHASES: (
        "the taxpayer's list of purchases from suppliers abroad on which they account for the VAT "
        "themselves (reverse charge)"
    ),
    DocumentKind.TRIAL_BALANCE: (
        "the taxpayer's accounts with their debit and credit balances, at a date or for a period"
    ),
    DocumentKind.GENERAL_LEDGER: "postings to the taxpayer's accounts, a line per journal entry",
    DocumentKind.BANK_STATEMENT: (
        "money in and out of a bank account - a statement, or a listing of the deposits or receipts into one"
    ),
    DocumentKind.POS_REPORT: "takings recorded at the point of sale, by day, shift or terminal",
    DocumentKind.SALES_INVOICE: "individual sales invoices, or an extract of them, rather than a register",
    DocumentKind.PURCHASE_INVOICE: (
        "individual purchase invoices, or an extract of them, rather than a register"
    ),
    DocumentKind.CREDIT_NOTE: "credit notes issued or received",
    DocumentKind.DEBIT_NOTE: "debit notes issued or received",
    DocumentKind.EXPORT_DOCUMENTATION: (
        "evidence that goods left the Kingdom: bills of lading, airway bills, export certificates"
    ),
    DocumentKind.PAYMENT_EVIDENCE: "evidence that a payment was made or received",
    DocumentKind.ADJUSTMENT_SCHEDULE: "a schedule of adjustments to a return or to the books",
    DocumentKind.PREVIOUS_VAT_RETURN: "a VAT return for an earlier period",
    DocumentKind.SUPPORTING_SCHEDULE: "a working or schedule prepared to support a figure",
    DocumentKind.CONTRACT: "a contract or agreement",
    DocumentKind.OTHER: "anything else",
}

#: Rows shown to the reader of what a sheet is. Enough to see the headings
#: and what the lines hold; the kind of a register does not change on row 31.
SAMPLE_ROWS = 30
#: Rows shown from the foot of a longer sheet, where its totals sit.
TAIL_ROWS = 3
#: Columns shown. A sheet wider than this is shown in part, and says so.
SAMPLE_COLUMNS = 30
#: Characters of one cell shown. A cell is evidence by its words, and a
#: paragraph pasted into one is not read for its tenth sentence.
CELL_CHARACTERS = 80
#: Data rows shown to the reader of which column is which.
COLUMN_ROWS = 15
#: Rows the arithmetic is checked over. A relation that holds on the first few
#: hundred lines of a register holds on it; it is not re-proved to the end.
CHECK_ROWS = 500
#: Of the rows that can be tested, how many must agree for an amount column to
#: be accepted. Not all: a register carries the odd credit line, rounding
#: correction or mis-keyed row, and the question is what the column is, not
#: whether every line in it is right - that is what the rules are for.
AGREEING = Decimal("0.8")

#: The rates a line may lawfully carry: each standard rate the Kingdom has
#: had, and nothing. The law rather than anything about a file.
_RATES: tuple[Decimal, ...] = tuple(sorted({period.rate for period in STANDARD_RATES} | {ZERO_RATE}))

_CELL = re.compile(r"^\s*([A-Za-z]{1,3})\s*(\d{1,7})\s*$")
_LETTERS = re.compile(r"^\s*([A-Za-z]{1,3})\s*$")


# ------------------------------------------------------------------ positions
def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA: the letter a spreadsheet shows above the column."""
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def column_index(letters: str) -> int | None:
    """A -> 0. None for anything that is not a column letter."""
    match = _LETTERS.match(letters or "")
    if match is None:
        return None
    index = 0
    for char in match.group(1).upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def cell_text(value: object) -> str:
    """A cell as the reader is shown it, and as a quote is checked against."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date() if value.time() == datetime.min.time() else value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).split())


def _same_words(text: str) -> str:
    return fold(" ".join(text.split())).casefold()


# --------------------------------------------------------------- what it is
@dataclass(frozen=True, slots=True)
class Quote:
    """One cell a reading was taken from, and the words it quoted."""

    cell: str
    quote: str


@dataclass(frozen=True, slots=True)
class KindReading:
    """What a worksheet was read as, and the cells it was read from."""

    #: Whether the model returned a reading that survived the checks. False
    #: covers every way of having none: no model, an unreadable reply, a kind
    #: that is not ours, or a reading whose every quote was not in its cell.
    read: bool
    #: None where the model read the sheet and said it could not tell.
    kind: DocumentKind | None = None
    reason: str = ""
    evidence: tuple[Quote, ...] = ()
    #: Quotes discarded for not being in the cell they named.
    discarded: int = 0
    #: Why nothing usable came back. Empty when a kind was read.
    note: str = ""
    #: No model is configured: the offline stand-in answered. Nothing was
    #: read, and nothing is recorded as though a reading had been attempted.
    stand_in: bool = False

    @staticmethod
    def unread(note: str, *, discarded: int = 0) -> KindReading:
        return KindReading(read=False, note=note, discarded=discarded)

    def as_dict(self) -> dict:
        return {
            "read": self.read,
            "kind": self.kind.value if self.kind else None,
            "reason": self.reason,
            "evidence": [{"cell": quote.cell, "quote": quote.quote} for quote in self.evidence],
            "discarded": self.discarded,
            "note": self.note,
        }


def kinds_as_text(kinds: tuple[DocumentKind, ...] = ATTACHABLE_KINDS) -> str:
    return "\n".join(
        f"{kind.value} - {DOCUMENT_KIND_LABELS[kind]}: {KIND_DESCRIPTIONS[kind]}" for kind in kinds
    )


def grid(rows: list[list[object]]) -> str:
    """The sheet as the reader of what it is sees it: each filled cell by its position.

    Blank rows and blank cells are left out, so a register with five empty rows
    above its headings shows its headings first. The positions are the file's
    own, which is what makes a quote checkable against the cell it names.
    """
    filled = [(number, row) for number, row in enumerate(rows, start=1) if not is_blank_row(row)]
    shown = filled[:SAMPLE_ROWS]
    tail = [entry for entry in filled[-TAIL_ROWS:] if entry not in shown] if len(filled) > SAMPLE_ROWS else []
    lines = [_grid_line(number, row) for number, row in shown]
    if tail:
        lines.append(f"... {len(filled) - len(shown) - len(tail)} more row(s) not shown ...")
        lines.extend(_grid_line(number, row) for number, row in tail)
    if any(len(row) > SAMPLE_COLUMNS for _, row in filled):
        lines.append(f"(Only the first {SAMPLE_COLUMNS} columns are shown.)")
    return "\n".join(lines)


def _grid_line(number: int, row: list[object]) -> str:
    cells = [
        f"{column_letter(index)}{number}: {text[:CELL_CHARACTERS]}"
        for index, cell in enumerate(row[:SAMPLE_COLUMNS])
        if (text := cell_text(cell))
    ]
    return " | ".join(cells)


def checked_quotes(rows: list[list[object]], evidence: object) -> tuple[tuple[Quote, ...], int]:
    """The quotes that are in the cell they name, and how many were not.

    Compared word for word, after the orthography the column mapper also folds
    away - a hamza written or left off, a final yeh or alef maqsura - so a quote
    copied from an Arabic cell is not refused over a letter the file itself
    writes two ways. Nothing looser: a quote is a part of the cell, in order.
    """
    kept: list[Quote] = []
    discarded = 0
    for item in evidence if isinstance(evidence, list) else []:
        if not isinstance(item, dict):
            discarded += 1
            continue
        cell = str(item.get("cell") or "").strip().upper()
        quote = " ".join(str(item.get("quote") or "").split())
        match = _CELL.match(cell)
        if match is None or not quote:
            discarded += 1
            continue
        column = column_index(match.group(1))
        row = int(match.group(2)) - 1
        held = (
            cell_text(rows[row][column])
            if column is not None and 0 <= row < len(rows) and column < len(rows[row])
            else ""
        )
        if held and _same_words(quote) in _same_words(held):
            kept.append(Quote(cell=cell, quote=quote))
        else:
            discarded += 1
    return tuple(kept[:4]), discarded


def supports(kind: DocumentKind, rows: list[list[object]]) -> bool:
    """Whether this sheet has the structure the kind's own reader needs.

    For a table, a header row its reader can find. A reading that the sheet is
    a purchase register means nothing to a parser that cannot find where the
    register's columns start, and filing it there would only exchange a hold
    for a failed read. Anything that is not a table has no such shape to look
    for, and is read as stated.
    """
    if kind not in TABULAR_KINDS:
        return True
    return find_header_row(rows, kind) is not None


async def read_kind(
    agent: SheetKindAgent,
    *,
    case_id: str,
    sheet_name: str,
    rows: list[list[object]],
    kinds: tuple[DocumentKind, ...] = ATTACHABLE_KINDS,
) -> KindReading:
    """One blind reading of what a worksheet is, with everything unusable stripped out."""
    if not any(not is_blank_row(row) for row in rows):
        return KindReading.unread("The sheet is empty.")
    try:
        raw = await agent.run(case_id=case_id, kinds=kinds_as_text(kinds), sheet=sheet_name, cells=grid(rows))
    except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
        return KindReading.unread(f"The sheet could not be read by the model: {type(error).__name__}.")

    payload = parse_object(raw)
    if payload is not None and payload.get("stand_in"):
        return KindReading(read=False, stand_in=True)
    if payload is None or "kind" not in payload:
        return KindReading.unread("The model's reading did not come back in a form that could be used.")

    stated = str(payload.get("kind") or "").strip().upper()
    reason = " ".join(str(payload.get("reason") or "").split())[:600]
    if not stated:
        return KindReading(read=True, kind=None, reason=reason, note="The model could not tell what it is.")
    try:
        kind = DocumentKind(stated)
    except ValueError:
        return KindReading.unread(f"The model named a kind that is not one of ours ({stated[:40]}).")
    if kind not in kinds:
        return KindReading.unread(f"The model named a kind that is not one of ours ({stated[:40]}).")

    evidence, discarded = checked_quotes(rows, payload.get("evidence"))
    if not any(any(char.isalpha() for char in quote.quote) for quote in evidence):
        return KindReading.unread(
            "The model's reading was set aside: none of the words it quoted is in the cell it named.",
            discarded=discarded,
        )
    return KindReading(read=True, kind=kind, reason=reason, evidence=evidence, discarded=discarded)


# ------------------------------------------------------- which column is which
@dataclass(frozen=True, slots=True)
class ColumnAnswer:
    """One field placed by the model, and how the placing was checked."""

    field: str
    #: The column, or None for an optional field the sheet does not carry.
    column: int | None
    header: str
    reason: str
    #: What the check rested on: "arithmetic" where the rows' own sums bore
    #: it out, "shape" where only the cells' shape could be tested, "absent"
    #: for an optional field the model said the sheet does not carry.
    basis: str

    def as_dict(self) -> dict:
        return {
            "field": self.field,
            "column": self.column,
            "header": self.header,
            "reason": self.reason,
            "basis": self.basis,
        }


@dataclass(frozen=True, slots=True)
class ColumnRejection:
    """An answer that did not survive the checks, and which one stopped it."""

    field: str
    column: str
    why: str

    def as_dict(self) -> dict:
        return {"field": self.field, "column": self.column, "why": self.why}


@dataclass(frozen=True, slots=True)
class ColumnReading:
    """What the model placed on one sheet, after checking."""

    read: bool
    accepted: tuple[ColumnAnswer, ...] = ()
    rejected: tuple[ColumnRejection, ...] = ()
    #: Fields asked about that the reply did not answer.
    unanswered: tuple[str, ...] = ()
    note: str = ""
    #: No model is configured; see :attr:`KindReading.stand_in`.
    stand_in: bool = False

    def as_dict(self) -> dict:
        return {
            "read": self.read,
            "accepted": [answer.as_dict() for answer in self.accepted],
            "rejected": [rejection.as_dict() for rejection in self.rejected],
            "unanswered": list(self.unanswered),
            "note": self.note,
        }


def open_fields(mapping: Mapping) -> tuple[str, ...]:
    """The fields standing between this mapping and a sheet that can be read.

    Exactly what makes a mapping incomplete and nothing more: a field two
    columns read as equally, a required field no column read as, and - on a
    sheet whose figure columns all failed to bind - the figures themselves.
    An optional field the vocabulary simply did not find is not asked about:
    its absence is reported where the rules that need it are, as it was.
    """
    fields = [binding.field for binding in mapping.ambiguous]
    fields += [binding.field for binding in mapping.unresolved_required if binding.field not in fields]
    if mapping.figures_unbound:
        fields += [
            canonical.name
            for canonical in mappable_fields(mapping.document_kind)
            if canonical.type is FieldType.MONEY and canonical.name not in fields
        ]
    return tuple(fields)


def _purpose(canonical: CanonicalField) -> str:
    return (canonical.purpose or canonical.name.replace("_", " ")).rstrip(". ")


def columns_as_text(mapping: Mapping) -> str:
    taken = {binding.column_index: binding.field for binding in mapping.bindings if binding.bound}
    lines = []
    for index, header in enumerate(mapping.headers):
        held = f"   (taken: {taken[index].replace('_', ' ')})" if index in taken else ""
        lines.append(f"{column_letter(index)} | {header or '(no heading)'}{held}")
    return "\n".join(lines)


def rows_as_text(rows: list[list[object]], mapping: Mapping) -> str:
    start = (mapping.header_row or 0) + 1
    numbered = enumerate(rows[start:], start=start + 1)
    shown = [(number, row) for number, row in numbered if not is_blank_row(row)]
    lines = []
    for number, row in shown[:COLUMN_ROWS]:
        cells = [
            f"{column_letter(index)}={text[:CELL_CHARACTERS]}"
            for index, cell in enumerate(row[: len(mapping.headers)])
            if (text := cell_text(cell))
        ]
        lines.append(f"row {number}: " + " | ".join(cells))
    return "\n".join(lines)


def fields_as_text(mapping: Mapping, asked: tuple[str, ...]) -> str:
    schema = {canonical.name: canonical for canonical in mappable_fields(mapping.document_kind)}
    by_field = mapping.by_field()
    lines = []
    for name in asked:
        canonical = schema[name]
        need = "required" if canonical.required else "optional"
        line = f"{name} ({need}, {canonical.type.value.lower()}): {_purpose(canonical)}"
        binding = by_field.get(name)
        if binding is not None and binding.candidates:
            offered = ", ".join(
                f"{column_letter(candidate.column_index)} '{candidate.header}'"
                for candidate in binding.candidates
            )
            line += f". The headings suggested: {offered}"
        lines.append(line)
    return "\n".join(lines)


async def read_columns(
    agent: SheetColumnsAgent,
    *,
    case_id: str,
    rows: list[list[object]],
    mapping: Mapping,
) -> ColumnReading:
    """One reading of the fields a mapping left open, checked against the sheet."""
    asked = open_fields(mapping)
    if not asked or mapping.header_row is None:
        return ColumnReading(read=False, note="Nothing on this sheet was left open.")
    try:
        raw = await agent.run(
            case_id=case_id,
            kind=DOCUMENT_KIND_LABELS[mapping.document_kind],
            columns=columns_as_text(mapping),
            rows=rows_as_text(rows, mapping),
            fields=fields_as_text(mapping, asked),
        )
    except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
        return ColumnReading(
            read=False, note=f"The columns could not be read by the model: {type(error).__name__}."
        )

    payload = parse_object(raw)
    if payload is not None and payload.get("stand_in"):
        return ColumnReading(read=False, stand_in=True)
    answers = payload.get("columns") if payload is not None else None
    if not isinstance(answers, list):
        return ColumnReading(
            read=False, note="The model's reading did not come back in a form that could be used."
        )

    accepted, rejected = check_columns(rows, mapping, asked, answers)
    placed = {answer.field for answer in accepted} | {rejection.field for rejection in rejected}
    return ColumnReading(
        read=True,
        accepted=accepted,
        rejected=rejected,
        unanswered=tuple(name for name in asked if name not in placed),
    )


def check_columns(
    rows: list[list[object]],
    mapping: Mapping,
    asked: tuple[str, ...],
    answers: list,
) -> tuple[tuple[ColumnAnswer, ...], tuple[ColumnRejection, ...]]:
    """The answers that survive every check, and why each of the others did not."""
    schema = {canonical.name: canonical for canonical in mappable_fields(mapping.document_kind)}
    taken = {binding.column_index: binding.field for binding in mapping.bindings if binding.bound}
    width = len(mapping.headers)
    body = [row for row in rows[(mapping.header_row or 0) + 1 :] if not is_blank_row(row)][:CHECK_ROWS]
    shapes = column_shapes(body)

    first: dict[str, dict] = {}
    for answer in answers:
        name = str(answer.get("field") or "").strip() if isinstance(answer, dict) else ""
        if name and name not in first:
            first[name] = answer

    rejected: list[ColumnRejection] = []
    candidates: dict[str, tuple[int | None, str]] = {}
    for name, answer in first.items():
        letters = str(answer.get("column") or "").strip().upper()
        reason = " ".join(str(answer.get("reason") or "").split())[:400]
        if name not in asked:
            rejected.append(ColumnRejection(name, letters, "Not one of the fields that was asked about."))
            continue
        canonical = schema[name]
        if not letters or answer.get("absent") is True:
            if canonical.required:
                rejected.append(
                    ColumnRejection(
                        name,
                        letters,
                        "The model found no column for it. A required field is not set aside on a "
                        "model's word: the auditor is asked.",
                    )
                )
            else:
                candidates[name] = (None, reason)
            continue
        column = column_index(letters)
        if column is None or column >= width:
            rejected.append(ColumnRejection(name, letters, "There is no such column on this sheet."))
            continue
        if column in taken:
            rejected.append(
                ColumnRejection(
                    name, letters, f"That column is already read as {taken[column].replace('_', ' ')}."
                )
            )
            continue
        shape = shapes.get(column)
        if shape is None or shape.filled == 0:
            rejected.append(ColumnRejection(name, letters, "That column holds nothing below its heading."))
            continue
        if not fits(canonical, shape):
            rejected.append(
                ColumnRejection(
                    name,
                    letters,
                    f"Its cells are not what {name.replace('_', ' ')} holds ({_shape_of(canonical)}).",
                )
            )
            continue
        candidates[name] = (column, reason)

    # A column holds one figure. Given to two fields in one reply, it settles
    # neither - the same rule an auditor's answer is held to.
    uses = Counter(column for column, _ in candidates.values() if column is not None)
    for name, (column, _) in list(candidates.items()):
        if column is not None and uses[column] > 1:
            rejected.append(
                ColumnRejection(
                    name, column_letter(column), "The same column was given to more than one field."
                )
            )
            del candidates[name]

    bases, failures = _arithmetic(mapping, body, candidates)
    accepted: list[ColumnAnswer] = []
    for name, (column, reason) in candidates.items():
        if name in failures:
            letters = column_letter(column) if column is not None else ""
            rejected.append(ColumnRejection(name, letters, failures[name]))
            continue
        accepted.append(
            ColumnAnswer(
                field=name,
                column=column,
                header=mapping.headers[column] if column is not None else "",
                reason=reason,
                basis="absent" if column is None else bases.get(name, "shape"),
            )
        )
    order = {name: index for index, name in enumerate(asked)}
    accepted.sort(key=lambda answer: order.get(answer.field, len(order)))
    return tuple(accepted), tuple(rejected)


def _shape_of(canonical: CanonicalField) -> str:
    return {
        FieldType.MONEY: "amounts",
        FieldType.QUANTITY: "quantities",
        FieldType.RATE: "rates",
        FieldType.FLAG: "yes or no",
        FieldType.DATE: "dates",
        FieldType.CATEGORY: "a handful of categories",
    }.get(canonical.type, "values that vary by line")


# ------------------------------------------------------------------ arithmetic
def _triplet(kind: DocumentKind) -> tuple[str, str, str] | None:
    """The net, the VAT and the gross of a register-shaped kind, by field name."""
    names = {canonical.name for canonical in mappable_fields(kind)}
    vat = "output_vat" if "output_vat" in names else "input_vat" if "input_vat" in names else ""
    if not vat or "net_consideration" not in names or "gross_amount" not in names:
        return None
    return "net_consideration", vat, "gross_amount"


def _tolerance(amount: Decimal) -> Decimal:
    """A rounding difference, not a different figure: five halalas, plus a
    hundredth of a percent of the amount for lines that were rounded twice."""
    return Decimal("0.05") + abs(amount) * Decimal("0.0001")


def _figure(row: list[object], column: int) -> Decimal | None:
    return money(row[column]) if column < len(row) else None


def _arithmetic(
    mapping: Mapping, body: list[list[object]], candidates: dict[str, tuple[int | None, str]]
) -> tuple[dict[str, str], dict[str, str]]:
    """Which placed amounts the rows' own sums bear out, and which they refuse.

    Only the relations the law fixes: VAT is a lawful rate of the net, and the
    gross is the net plus the VAT. Each answer is tested against the other
    columns as they would stand if it were accepted - the mapper's own and the
    model's other answers together - so two answers that only agree with each
    other are tested together, and refused together when they do not.
    """
    triplet = _triplet(mapping.document_kind)
    if triplet is None:
        return {}, {}
    net, vat, gross = triplet
    columns = {binding.field: binding.column_index for binding in mapping.bindings if binding.bound}
    columns.update({name: column for name, (column, _) in candidates.items() if column is not None})

    bases: dict[str, str] = {}
    failures: dict[str, str] = {}
    placed = {name for name, (column, _) in candidates.items() if column is not None}
    if not placed & {net, vat, gross}:
        return bases, failures

    # VAT against the net: a lawful rate on most of the lines that state both.
    if vat in columns and net in columns and placed & {net, vat}:
        tested, agreeing, nil = 0, 0, 0
        for row in body:
            base, tax = _figure(row, columns[net]), _figure(row, columns[vat])
            if base is None or tax is None or base == 0:
                continue
            tested += 1
            nil += tax == 0
            agreeing += any(abs(tax - base * rate) <= _tolerance(base) for rate in _RATES)
        if tested and agreeing < tested * AGREEING:
            for name in placed & {net, vat}:
                failures[name] = (
                    f"On {tested - agreeing} of {tested} line(s) the VAT is not a lawful rate of the net, "
                    "so these two columns are not the net and the tax charged on it."
                )
        elif tested and nil < tested:
            for name in placed & {net, vat}:
                bases[name] = "arithmetic"
        elif tested and vat in placed and gross not in columns:
            # Nil on every line is a lawful rate, and also what any empty
            # column holds: it proves nothing about which column is the tax.
            failures[vat] = (
                "Every line of it is nil, which any empty column would also be; with no gross to tie it to, "
                "nothing in the sums says it is the tax."
            )

    # The gross against the net plus the VAT.
    if all(name in columns for name in triplet) and placed & set(triplet):
        tested, agreeing = 0, 0
        for row in body:
            figures = [_figure(row, columns[name]) for name in triplet]
            if any(figure is None for figure in figures) or figures[2] == 0:
                continue
            tested += 1
            agreeing += abs(figures[0] + figures[1] - figures[2]) <= _tolerance(figures[2])
        if tested and agreeing < tested * AGREEING:
            for name in placed & set(triplet):
                failures[name] = (
                    f"On {tested - agreeing} of {tested} line(s) the net and the VAT do not add up to the "
                    "gross, so these columns are not the three figures of one invoice."
                )
                bases.pop(name, None)
        elif tested:
            for name in placed & set(triplet):
                if name not in failures:
                    bases[name] = "arithmetic"
    return bases, failures
