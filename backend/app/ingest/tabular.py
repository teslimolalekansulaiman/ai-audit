"""Reading any row-per-record document through the column mapper.

One path for all four tabular types. The mapper says which column holds which
canonical field; this reads the cells under those columns, coerces each by the
type the schema declares for it, and keeps the raw text beside the parsed value
so a figure can always be traced back to what was in the file.

Nothing here knows a column name. It knows canonical field names and the types
they carry, which is what makes the same code read a sales register from one
accounting system and a bank statement from a different bank.

Rows that are not records - blanks, subtotals, the notes people leave at the
bottom of an export - are recorded as skipped with a reason rather than dropped.
A silently discarded row is a figure that does not add up later with nothing to
explain it, and a silently *kept* subtotal is worse: it double-counts a whole
population and every total downstream is wrong by exactly one duplicate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ..domain.documents import DocumentKind
from ..domain.money import money, quantise, rounding_drift
from .canonical import CanonicalField, FieldType, mappable_fields
from .mapper import (
    HEADER_FLOOR,
    ColumnShape,
    Mapping,
    find_header_row,
    header_at,
    header_score,
    map_headers,
)
from .preamble import Preamble
from .preamble import read as read_preamble
from .workbook import is_blank_row, read_sheet, to_date, to_text

#: Words that mark a summary line rather than a record, in either language.
SUBTOTAL_MARKERS = re.compile(
    r"\b(total|subtotal|sub-total|sum|grand\s*total|balance\s*c/?f|carried\s*forward"
    r"|الإجمالي|المجموع|الرصيد)\b",
    re.IGNORECASE,
)

#: Spellings of yes seen in real exports. Anything unrecognised stays None
#: rather than defaulting: "we do not know whether this was claimed" and "it was
#: not claimed" lead to different findings.
_TRUE = {"y", "yes", "true", "1", "recoverable", "claimed", "deductible", "نعم", "قابل للخصم"}
_FALSE = {"n", "no", "false", "0", "non-recoverable", "blocked", "not claimed", "لا", "غير قابل للخصم"}


@dataclass(slots=True)
class SkippedRow:
    row_number: int
    reason: str
    #: What the row was, where that is a fact rather than prose: "heading" for
    #: a trial balance line that is the checked sum of the accounts beneath it.
    #: A screen counts those apart from totals and notes, because a chart's
    #: group headings are accounts the file lists, not lines it failed to read.
    kind: str = ""


@dataclass(slots=True)
class TableRow:
    """One record, keyed by the column each canonical field is stored under."""

    row_number: int
    values: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, str] = field(default_factory=dict)
    #: What the row carried in columns no field reads, by column index. Kept
    #: for the reader that has to build something from the file's own words -
    #: a trial balance with no codes identifies its accounts from them.
    unread: dict[int, str] = field(default_factory=dict)

    def get(self, column: str) -> Any:
        return self.values.get(column)


@dataclass(slots=True)
class ParsedTable:
    kind: DocumentKind
    sheet_name: str
    mapping: Mapping | None
    rows: list[TableRow] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    error: str | None = None
    #: What the rows above the table said about the document itself.
    #:
    #: Read for every kind rather than only for a statement, because the cost of
    #: reading it is one pass over rows already in memory and the cost of not
    #: reading it was rule 22's whole inter-account exclusion: a deposit claiming
    #: a transfer from "ABC" could not be put beside the fact, printed in the
    #: file's own header, that the account belongs to somebody else.
    preamble: Preamble = field(default_factory=Preamble)
    #: What the file's own totals line said each money column came to, by
    #: canonical column. Empty where the file stated no totals.
    #:
    #: Kept rather than discarded with the rest of the row, and that is the
    #: whole point of it. The totals line is excluded from :attr:`rows` because
    #: keeping it double-counts the population - but thrown away entirely, the
    #: one thing the file asserts about itself can never be tested, and a file
    #: whose totals line says 450,652 over rows summing to 400,000 reads as a
    #: clean register of 400,000. Nothing here compares the two; it carries the
    #: claim so a rule can.
    stated_totals: dict[str, Decimal] = field(default_factory=dict)
    #: Which line stated them, for a finding that has to point at it.
    stated_totals_row: int | None = None
    #: The line where a second table begins, where the sheet carries one.
    #:
    #: Everything from there down is a different table under its own header and
    #: is not this one's population. Recorded rather than only stopped at,
    #: because rows this could not read are rows somebody has to be told about:
    #: an absence that is visible is a limitation of the file, and a silent one
    #: is a register reported as complete when part of the sheet was never read.
    second_table_row: int | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.mapping is not None

    @property
    def unmapped_columns(self) -> list[str]:
        """Headers this sheet carries that the schema has no field for."""
        return list(self.mapping.unmapped_headers) if self.mapping else []

    def dates(self, column: str) -> tuple[date | None, date | None]:
        found = sorted(v for row in self.rows if isinstance(v := row.get(column), date))
        return (found[0], found[-1]) if found else (None, None)


def parse_table(
    data: bytes,
    kind: DocumentKind,
    sheet_name: str | None = None,
    *,
    profile: dict[str, int | None] | None = None,
) -> ParsedTable:
    """Reads one sheet of one document type. Never raises for bad content."""
    sheet, rows = read_sheet(data, sheet_name)
    return parse_rows(rows, kind, sheet_name=sheet, profile=profile)


def _header_words(rows: list[list[object]], index: int) -> tuple[str, ...]:
    """One row's cells as words, for telling one header row from another.

    Compared rather than scored. Two rows may both read as headers and mean
    different things: the same columns again is an export repeating its header
    down the page, and different columns are a different table.
    """
    if not 0 <= index < len(rows):
        return ()
    return tuple(
        " ".join(str(cell).split()).casefold()
        for cell in rows[index]
        if cell is not None and str(cell).strip()
    )


def parse_rows(
    rows: list[list[object]],
    kind: DocumentKind,
    *,
    sheet_name: str = "",
    profile: dict[str, int | None] | None = None,
) -> ParsedTable:
    """The parse, from rows already read. Split out so a caller that has the
    sheet in hand - the confirmation flow, a re-parse after a mapping changed -
    does not read the workbook twice."""
    header_index = find_header_row(rows, kind)
    if header_index is None:
        return ParsedTable(
            kind=kind,
            sheet_name=sheet_name,
            mapping=None,
            error=(
                "No header row could be identified. The sheet may hold a different document "
                "type, or its headers may sit below the rows that were scanned."
            ),
        )

    # The header row, with the group row above it folded in where the file
    # groups its columns. Read a row at a time, six figure columns headed
    # "debit / credit / debit / credit / debit / credit" say nothing about which
    # is the opening balance and which the movement.
    body = rows[header_index + 1 :]
    own_header = _header_words(rows, header_index)
    contents = _table_body(rows, header_index, kind, own_header)
    filled, shapes = _filled_columns(body), column_shapes(contents)
    mapping = map_headers(
        header_at(rows, header_index, kind),
        kind,
        header_row=header_index,
        profile=profile,
        filled=filled,
        shapes=shapes,
    )
    if kind is DocumentKind.TRIAL_BALANCE:
        # Three bare debit/credit pairs say nothing in their headings about
        # which tier is which, and the file's arithmetic does. See tiers.
        from .tiers import bind as bind_tiers

        mapping = bind_tiers(mapping, contents, filled=filled, shapes=shapes)
    failure = mapping.failure()
    if failure is not None:
        return ParsedTable(kind=kind, sheet_name=sheet_name, mapping=mapping, error=failure)

    preamble = read_preamble(rows, header_index)
    schema = {f.name: f for f in mappable_fields(kind)}
    columns = {
        binding.field: binding.column_index
        for binding in mapping.bindings
        if binding.column_index is not None
    }

    identity = _identity_fields(kind)
    money_fields = [f.name for f in schema.values() if f.type is FieldType.MONEY]
    bound_columns = set(columns.values())

    parsed: list[TableRow] = []
    skipped: list[SkippedRow] = []
    stated_totals: dict[str, Decimal] = {}
    stated_row: int | None = None
    second_table: int | None = None

    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if is_blank_row(row):
            continue

        cells = {name: _cell(row, index) for name, index in columns.items()}
        has_money = any(money(cells.get(name)) is not None for name in money_fields)
        has_identity = any(to_text(cells.get(name)) for name in identity)

        # A row carrying no figure in any money column, that reads as a header
        # row, is where this table ends or where its own header repeats.
        #
        # The money is the guard and it is doing the heavy lifting. Scoring
        # alone would put every register one unlucky row from being truncated:
        # a line of mostly words can bind enough of a schema to read as a
        # header, and a reading that stopped there would drop the rest of the
        # population and report what was left as the whole of it. A transaction
        # states an amount. Nothing that states one is tested here at all.
        #
        # And it is why `_not_a_record` below cannot do this job: the row that
        # prompted all of this has an identifying reference - the words
        # "invoice number", in Arabic - and no amounts, which is a record as
        # far as that function is concerned.
        if not has_money and header_score(rows, offset - 1, kind) >= HEADER_FLOOR:
            # The same columns again is an export repeating its header down the
            # page, and the rows after it are still this table. Different
            # columns are a different table, and they are not.
            if _header_words(rows, offset - 1) == own_header:
                skipped.append(SkippedRow(offset, "The header row, repeated further down the sheet."))
                continue
            second_table = offset
            break

        reason = _not_a_record(row, cells, identity, has_money=has_money, has_identity=has_identity)
        if reason:
            skipped.append(SkippedRow(offset, reason))
            # Still out of the population, and no longer silent about what it
            # claimed. A line the file labelled as its total is the one
            # assertion the file makes about its own completeness, and until
            # now it was dropped with the rest of the row - so a totals line
            # disagreeing with the rows above it could not be found by
            # anything. Recorded for the rule that tests it; the last one wins,
            # because a sheet with section subtotals ends with the grand total.
            if has_money and _is_a_summary(reason):
                claimed = _money_cells(cells, schema)
                if claimed:
                    stated_totals, stated_row = claimed, offset
            continue

        values: dict[str, Any] = {}
        raw: dict[str, str] = {}
        for name, canonical in schema.items():
            if name not in cells:
                continue
            cell = cells[name]
            if cell is None or str(cell).strip() == "":
                continue
            values[canonical.column] = _coerce(cell, canonical)
            raw[name] = str(cell).strip()
        unread = {
            index: str(cell).strip()
            for index, cell in enumerate(row)
            if index not in bound_columns and cell is not None and str(cell).strip()
        }

        parsed.append(TableRow(row_number=offset, values=values, raw=raw, unread=unread))

    if second_table is not None:
        # Named one by one rather than counted, because the auditor's question
        # is which rows were not read, and a count cannot answer it.
        for index in range(second_table - 1, len(rows)):
            if is_blank_row(rows[index]):
                continue
            skipped.append(
                SkippedRow(
                    index + 1,
                    f"Below a second header row at line {second_table}. This sheet carries more "
                    "than one table, and these rows belong to the one this reading did not take.",
                )
            )

    totals = _totals_row(parsed, schema)
    if totals is not None:
        parsed.pop()
        skipped.append(
            SkippedRow(totals.row_number, "Every figure on this line is the sum of the lines above it.")
        )
        # Found by arithmetic rather than by a word, so it agrees by
        # construction and the rule testing it will say so. Carried anyway: a
        # check that reports which basis it used is worth more than one that
        # reports nothing on the files where the answer is good news.
        if not stated_totals:
            stated_totals = {
                column: value
                for column in {f.column for f in schema.values() if f.type is FieldType.MONEY}
                if isinstance(value := totals.get(column), Decimal)
            }
            stated_row = totals.row_number

    return ParsedTable(
        kind=kind,
        sheet_name=sheet_name,
        mapping=mapping,
        rows=parsed,
        skipped=skipped,
        preamble=preamble,
        stated_totals=stated_totals,
        stated_totals_row=stated_row,
        second_table_row=second_table,
    )


#: Reasons from :func:`_not_a_record` that mean "this line summarises the ones
#: above it" rather than "this line is not a record at all".
#:
#: Matched on the reason the skip already produced rather than re-testing the
#: row, so there is one place that decides what a summary line is and the two
#: cannot drift apart into a line that is skipped as a subtotal here and read
#: as something else there.
_SUMMARY_REASONS = (
    "Looks like a subtotal or summary line, not a record.",
    "The reference reads as a summary rather than a record.",
)


def _is_a_summary(reason: str) -> bool:
    return reason in _SUMMARY_REASONS


def _money_cells(cells: dict[str, object], schema: dict[str, CanonicalField]) -> dict[str, Decimal]:
    """The money this line states, by the column each figure belongs to."""
    found: dict[str, Decimal] = {}
    for name, canonical in schema.items():
        if canonical.type is not FieldType.MONEY:
            continue
        value = money(cells.get(name))
        if value is not None:
            found[canonical.column] = value
    return found


#: A file needs more lines than this before a last line summing them is read as
#: a total. Two rows where the second is the first are two rows, not a total.
_MIN_ROWS_FOR_A_TOTAL = 3

#: And the sum has to be over more than one column. A single column agreeing
#: could be a coincidence between two accounts; three columns agreeing to the
#: halala is a summary of the population above it.
_MIN_COLUMNS_FOR_A_TOTAL = 2


def _totals_row(rows: list[TableRow], schema: dict[str, CanonicalField]) -> TableRow | None:
    """The last line, when every figure on it is the sum of the lines above.

    The structural half of the subtotal guard. :data:`SUBTOTAL_MARKERS` catches
    a line that says what it is - "Total", "الإجمالي" - and misses one that says
    something else: a trial balance footer reading "120 records" carries the
    column totals and no word this engine knows, and read as an account it
    doubles the whole population. What it cannot hide is the arithmetic, so that
    is what is tested. Nothing here reads a word.

    To the drift rounding allows, and no further. That footer stated its closing
    debits as 39,960,702.794920154 - its system's sum of balances held to more
    places than the cells show - over 119 lines that, each rounded to the
    halala, add up to 39,960,702.80. Held to exact agreement, two of its six
    columns were a halala out, the line was read as a 120th account, and every
    total the trial balance checks quoted was twice the file's own.
    """
    if len(rows) < _MIN_ROWS_FOR_A_TOTAL:
        return None
    last, above = rows[-1], rows[:-1]
    columns = {f.column for f in schema.values() if f.type is FieldType.MONEY}

    agreed = 0
    for column in columns:
        stated = last.get(column)
        if not isinstance(stated, Decimal):
            continue
        summed = [v for row in above if isinstance(v := row.get(column), Decimal)]
        total = sum(summed, Decimal(0))
        # A column of zeros sums to zero and the last line reads zero too. That
        # agrees with everything and evidences nothing.
        if total == 0:
            continue
        if abs(quantise(stated) - quantise(total)) > rounding_drift(len(summed)):
            return None
        agreed += 1
    return last if agreed >= _MIN_COLUMNS_FOR_A_TOTAL else None


# --------------------------------------------------------------------- coercion
def _coerce(cell: object, canonical: CanonicalField) -> Any:
    match canonical.type:
        case FieldType.MONEY:
            return money(cell)
        case FieldType.DATE:
            return to_date(cell)
        case FieldType.RATE:
            return to_rate(cell)
        case FieldType.FLAG:
            return to_flag(cell)
        case FieldType.QUANTITY:
            return to_quantity(cell)
        case _:
            return to_text(cell)


def to_quantity(cell: object) -> Decimal | None:
    """A number that is not money: a weight, a count, a volume.

    Read exactly as written rather than quantised to two places. A money parser
    would turn 1,300.5 kilograms into 1300.50, which is a different statement
    about the file than the file made, and would silently round a unit that
    happens to be counted in grams.
    """
    if cell is None:
        return None
    if isinstance(cell, bool):
        return None
    if isinstance(cell, int | float | Decimal):
        return Decimal(str(cell))
    text = str(cell).strip().replace(",", "").replace(" ", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ArithmeticError, ValueError):
        return None


def to_rate(cell: object) -> Decimal | None:
    """A VAT rate, however the file writes it.

    ``15%``, ``15`` and ``0.15`` all mean the same thing and all three appear in
    real exports. A bare number above 1 is read as a percentage - no VAT rate is
    1500%, and reading 15 as a multiplier would turn a correct line into a
    catastrophic exception.
    """
    if cell is None:
        return None
    text = str(cell).strip()
    if not text:
        return None

    percent = text.endswith("%")
    text = text.rstrip("%").strip().replace(",", "")
    try:
        value = Decimal(text)
    except (InvalidOperation, ArithmeticError, ValueError):
        return None

    if percent or value > 1:
        value = value / Decimal("100")
    return value.quantize(Decimal("0.000001"))


def to_flag(cell: object) -> bool | None:
    """Yes or no, or None when the file does not say.

    None is a real answer here. "We do not know whether this input VAT was
    claimed" and "it was not claimed" lead to different findings, and defaulting
    one to the other would manufacture or hide a claim.
    """
    if cell is None:
        return None
    if isinstance(cell, bool):
        return cell
    text = str(cell).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return None


# --------------------------------------------------------------------- helpers
def _cell(row: list[object], index: int) -> object:
    return row[index] if 0 <= index < len(row) else None


def _filled_columns(body: list[list[object]]) -> frozenset[int]:
    """Which columns the sheet puts anything at all in, below its header.

    Cheap and deliberately blunt: one non-blank cell anywhere counts. It is
    read as a tie-break on the mapping and nothing else, so what matters is
    only the difference between a column the file uses and one it declared and
    left entirely empty.
    """
    found: set[int] = set()
    for row in body:
        for index, cell in enumerate(row):
            if index not in found and cell is not None and str(cell).strip():
                found.add(index)
    return frozenset(found)


def _table_body(
    rows: list[list[object]], header_index: int, kind: DocumentKind, own_header: tuple[str, ...]
) -> list[list[object]]:
    """The rows of this table and no other, for reading what its columns hold.

    Stops where a second table begins - a row of words that reads as a header
    of its own - and leaves out the header repeated down the page. Either kept
    in would have a column read as holding words that sit in it only because
    another table's rows run on beneath. Only a row with no figure in it is
    tested, which is the same guard the reading below uses and what keeps
    this to a handful of rows on any real sheet.
    """
    found: list[list[object]] = []
    for index in range(header_index + 1, len(rows)):
        row = rows[index]
        if is_blank_row(row):
            continue
        words = _header_words(rows, index)
        if own_header and words == own_header:
            continue
        figures = any(money(cell) is not None for cell in row if cell is not None and str(cell).strip())
        if not figures and header_score(rows, index, kind) >= HEADER_FLOOR:
            break
        found.append(row)
        if len(found) >= _SHAPE_ROWS:
            break
    return found


#: Rows read to see what a column holds. Enough to see its shape; a column is
#: not re-read to the end of a forty-thousand-line register to learn it holds
#: amounts.
_SHAPE_ROWS = 500


#: A dash where a figure would be: the zero of an accounting export.
_DASH = re.compile(r"^[-\u2012\u2013\u2014\u2212]+$")
#: Below this a whole number reads as a code rather than an amount.
_SMALL = Decimal("1000")


def column_shapes(body: list[list[object]]) -> dict[int, ColumnShape]:
    """What each column's cells look like, by counting them.

    Counted with the parsers the rows will be read with, so a column the mapper
    is told holds numbers is one the parse would read numbers out of. A dash
    counts as a number: it is how an accounting export writes nil, and a debit
    column that is mostly dashes is still a debit column.
    """
    counts: dict[int, list[int]] = {}
    seen: dict[int, set[str]] = {}
    for row in body[:_SHAPE_ROWS]:
        for index, cell in enumerate(row):
            if cell is None or (isinstance(cell, str) and not cell.strip()):
                continue
            tally = counts.setdefault(index, [0, 0, 0, 0, 0])
            tally[0] += 1
            figure = Decimal(0) if _DASH.match(str(cell).strip()) else money(cell)
            if figure is not None or to_rate(cell) is not None:
                tally[1] += 1
                if figure is not None and figure == figure.to_integral_value() and abs(figure) < _SMALL:
                    tally[2] += 1
            if to_flag(cell) is not None:
                tally[3] += 1
            if figure is None and to_date(cell) is not None:
                tally[4] += 1
            seen.setdefault(index, set()).add(" ".join(str(cell).split()).casefold())
    return {
        index: ColumnShape(
            filled=filled,
            numbers=numbers,
            small_whole=small_whole,
            flags=flags,
            dates=dates,
            distinct=len(seen.get(index, ())),
        )
        for index, (filled, numbers, small_whole, flags, dates) in counts.items()
    }


def _identity_fields(kind: DocumentKind) -> tuple[str, ...]:
    """The fields that say a row is a record rather than a summary."""
    match kind:
        # The taxpayer's own trade listings are the registers filtered to one
        # direction, and are identified the same way. Without this they fell to
        # the empty default below, where every priced row is "amounts and
        # nothing identifying the record" - a file that mapped perfectly and
        # parsed to nothing.
        case DocumentKind.SALES_REGISTER | DocumentKind.TAXPAYER_EXPORTS:
            return ("invoice_number",)
        case (
            DocumentKind.PURCHASE_REGISTER
            | DocumentKind.TAXPAYER_IMPORTS
            | DocumentKind.EXEMPT_PURCHASES
            | DocumentKind.REVERSE_CHARGE_PURCHASES
        ):
            return ("vendor_invoice_number",)
        case DocumentKind.BANK_STATEMENT:
            return ("transaction_date", "description")
        case DocumentKind.TRIAL_BALANCE:
            return ("gl_account_code", "account_name")
        case DocumentKind.CUSTOMS_IMPORT | DocumentKind.CUSTOMS_EXPORT:
            # Either number identifies the declaration. A register that carries
            # only the provisional one is still a register of declarations, and
            # requiring the final number would discard every line of it as a
            # non-record.
            return ("declaration_number", "provisional_number")
        case _:
            return ()


def _not_a_record(
    row: list[object],
    cells: dict[str, object],
    identity: tuple[str, ...],
    *,
    has_money: bool,
    has_identity: bool,
) -> str | None:
    """Why this row is not a record, or None if it is one.

    The expensive mistake is keeping a subtotal: it silently double-counts the
    population it summarises, and every total after that is wrong by exactly one
    duplicate - which reconciles against nothing and looks like fraud.
    """
    joined = " ".join(str(cell) for cell in row if cell is not None)

    if not has_money and not has_identity:
        return "No identifying reference and no amounts."

    if has_money and not has_identity:
        if SUBTOTAL_MARKERS.search(joined):
            return "Looks like a subtotal or summary line, not a record."
        return "Carries amounts but nothing identifying the record."

    # An identity that is itself the word "total" is a summary someone typed
    # into the reference column.
    for name in identity:
        text = to_text(cells.get(name))
        if text and SUBTOTAL_MARKERS.fullmatch(text.strip()):
            return "The reference reads as a summary rather than a record."
    return None
