"""Parsing a VAT return workbook into box values.

A return is a form, not a table, and no two are laid out alike. The same box
arrives as "Standard rate sales %15" on one workbook, "Standard rated sales" on
the next, and in Arabic on a return filed in Arabic; the figures sit in whatever
columns the preparer used, with blank spacer columns between them.

So nothing here is read by position. Five roles are located on the sheet before
a single figure is taken:

    label       what the row is called, in either language
    box number  the ZATCA number - 1, 1.1, 7.2 - which is the same in both
    amount      the value declared
    adjustment  the correction to it, where the form carries one
    vat         the tax on it

The box number is the identifier to trust: it survives translation, rewording
and the difference between "rate" and "rated". Labels are matched underneath it,
folded and stemmed so those differences stop mattering, and Arabic wordings are
matched the same way as English ones.

Where the sheet names its columns they are read by name. Where it does not,
position is all there is - but it is checked before it is believed, because
returns routinely carry a rate between the value and the VAT, and reading a rate
as the VAT understates a taxpayer's output tax to a few halalas. The
reconciliation would then report their entire output VAT as undeclared, which is
a fabricated finding carrying a fabricated amount.

A form that splits one box across sub-rows - 1.1, 1.2, 1.3 for the standard rate
at 15%, at 5% and on government supplies - has those summed back into the box
the schema holds, because that is what the box means. Each sub-row is also kept
as a line of its own, with its adjustment and the rate it states: a sale to a
government body, a sale at the reduced rate and an ordinary sale at 15% are one
box on the form and three different things to evidence, and a sum is all a
reader of the box would otherwise ever see.

What could not be matched is reported rather than dropped.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.money import money
from ..domain.vat_return import BOX_ALIASES, BOXES_BY_CODE, VAT_BOXES, VatBox
from ..rag.text import fold, normalise_digits
from .mapping import normalise_header
from .workbook import is_blank_row, read_sheet, to_date, to_text


@dataclass(slots=True)
class ReturnLine:
    """One row of the return as the form states it, before its box adds it up.

    Kept because a box is a sum of different things. Box 1 on the current form
    is three rows - the standard rate, the reduced rate and supplies to
    government bodies - and each is evidenced differently, so a figure for the
    box alone cannot say what to ask for.
    """

    #: The number the form gives the row - "1.3" - or "" where it numbers none.
    code: str
    #: The row's own words, in whichever language it was filed in.
    label: str
    amount: Decimal | None
    #: The form's correction to the amount, where it carries an adjustment
    #: column. None where it carries none, which is not the same as zero.
    adjustment: Decimal | None
    vat: Decimal | None
    #: The rate the row states, as a fraction, from a rate column or from its
    #: own wording ("%15"). None where it states none: a rate assumed here
    #: would be checked against itself.
    rate: Decimal | None
    #: Where the rate was read from: "column", "label", or "" where unstated.
    rate_source: str
    row_number: int

    def to_json(self) -> dict:
        return {
            "code": self.code,
            "label": self.label,
            "amount": _text(self.amount),
            "adjustment": _text(self.adjustment),
            "vat": _text(self.vat),
            "rate": _text(self.rate),
            "rate_source": self.rate_source,
            "row": self.row_number,
        }


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


@dataclass(slots=True)
class BoxValue:
    box: VatBox
    amount: Decimal | None
    vat: Decimal | None
    row_number: int
    raw_label: str
    #: Further rows summed into this box, where the form split it across
    #: sub-rows such as 1.1 and 1.2. Empty when the box was one line.
    component_rows: list[int] = field(default_factory=list)
    #: Every row that reached this box, in the order the form states them -
    #: one where the box is one line, several where the form split it.
    lines: list[ReturnLine] = field(default_factory=list)

    @property
    def adjustment(self) -> Decimal | None:
        """The box's adjustments, where any line states one."""
        stated = [line.adjustment for line in self.lines if line.adjustment is not None]
        return sum(stated, Decimal("0")) if stated else None


@dataclass(slots=True)
class ParsedVatReturn:
    sheet_name: str
    boxes: dict[str, BoxValue] = field(default_factory=dict)
    unmatched_rows: list[str] = field(default_factory=list)
    period_from: date | None = None
    period_to: date | None = None
    error: str | None = None
    #: Where the five roles were found on this sheet. Reported rather than
    #: kept private: a return read from the wrong column is the one failure
    #: that produces confident, wrong figures, and this is what shows it.
    label_column: int = 0
    number_column: int | None = None
    header_columns: dict[str, int] = field(default_factory=dict)

    def amount(self, key: str) -> Decimal | None:
        entry = self.boxes.get(key)
        return entry.amount if entry else None

    def vat(self, key: str) -> Decimal | None:
        entry = self.boxes.get(key)
        return entry.vat if entry else None

    @property
    def present_keys(self) -> set[str]:
        return set(self.boxes)


#: Suffixes that separate one writing of a box from another rather than one box
#: from another: "rate"/"rated", "purchase"/"purchases", "supply"/"supplies".
_SUFFIXES: tuple[tuple[str, str], ...] = (("ies", "y"), ("es", ""), ("ed", ""), ("s", ""), ("d", ""))


def _stem(word: str) -> str:
    """The comparison form of one word. English only; Arabic is left whole."""
    for suffix, replacement in _SUFFIXES:
        if len(word) > 4 and word.endswith(suffix):
            return word[: -len(suffix)] + replacement
    return word


def _words(value: object) -> frozenset[str]:
    """The words of a label, in the form two writings of it share.

    ``fold`` does the work that matters for Arabic - diacritics, alef and ya
    variants, Arabic-Indic digits and tatweel all go - so a label typed with
    hamza and one typed without are the same word here. Stemming is applied
    afterwards and only bites on English.
    """
    folded = fold(normalise_header(value))
    return frozenset(_stem(word) for word in folded.split() if word)


#: A number that could be a ZATCA box: 1, 1.1, 7.2, 16. Not 1565217.4.
_BOX_NUMBER = re.compile(r"^(\d{1,2})(?:\.\d{1,2})?$")


def _code_of(cell: object) -> str | None:
    """The box code a cell names, if it names one.

    Sub-rows collapse to their box: a form splitting the standard rate into
    1.1 at 15% and 1.2 at 5% is still reporting box 1, and the schema holds
    box 1. Which sub-number carries which is not fixed either - the government
    supplies line is 1.3 on one return and 1 on another - so only the part
    before the point is read.
    """
    if cell is None:
        return None
    # Digits only, never the full fold: folding strips punctuation, and the
    # point in "1.1" is what says it is a sub-row rather than box 11.
    text = normalise_digits(str(cell).strip())
    match = _BOX_NUMBER.match(text)
    if match is None:
        return None
    return match.group(1) if match.group(1) in BOXES_BY_CODE else None


def _line_code_of(cell: object) -> str:
    """The row's own number as the form writes it - "1.3" - or "" where it is none.

    Kept whole, where :func:`_code_of` keeps only the box: which line of a box
    a row is matters once the lines are evidenced apart.
    """
    if cell is None:
        return ""
    text = normalise_digits(str(cell).strip())
    match = _BOX_NUMBER.match(text)
    if match is None or match.group(1) not in BOXES_BY_CODE:
        return ""
    return text


#: A percentage written into a row's wording: "%15", "15%", "(5 %)", "٪15".
_PERCENT = re.compile(r"(?:%\s*(\d{1,2}(?:[.,]\d{1,2})?))|(?:(\d{1,2}(?:[.,]\d{1,2})?)\s*%)")


def _rate_in_label(label: str) -> Decimal | None:
    """The rate a row's own wording states, as a fraction, where it states one.

    A percentage is a pattern, so this is read and never inferred: "Standard
    rate sales %15" states 15%, and "Standard rated sales" states nothing.
    """
    text = normalise_digits(label or "").replace("٪", "%")
    found = _PERCENT.search(text)
    if found is None:
        return None
    digits = (found.group(1) or found.group(2)).replace(",", ".")
    return (Decimal(digits) / 100).normalize()


def _rate_in_cell(cell: object) -> Decimal | None:
    """A rate column's cell as a fraction: 0.15, 15 and "15%" are all 15%."""
    if cell is None:
        return None
    text = normalise_digits(str(cell).strip()).replace("٪", "%").replace("%", "").strip()
    value = money(text)
    if value is None or value < 0:
        return None
    if value > 1:
        return (value / 100).normalize() if value <= 100 else None
    return value.normalize()


#: Aliases that are a bare box number. Matched exactly, never as words: the
#: token "1" appears in half the labels on a return.
def _is_numeric_alias(alias: str) -> bool:
    return alias.isdigit() or alias.startswith("box ")


def _match_by_words(label: str) -> VatBox | None:
    """The box a wording names, ignoring how the wording differs.

    Every word of a known wording must appear in the label, so "Standard rate
    sales %15" reaches the box worded "standard rated sales" - the rate, the
    percent sign and the ordering are noise, and what remains is the same three
    words. Bare box numbers are never matched here: the token "1" appears in
    half the labels on a return, and in the numbering column on every row of it.
    """
    label_words = _words(label)
    if not label_words:
        return None

    best: VatBox | None = None
    best_size = 0
    for box in VAT_BOXES:
        for alias in BOX_ALIASES[box.key]:
            if _is_numeric_alias(alias):
                continue
            alias_words = _words(alias)
            # The longest wording that fits wins, so "zero rated domestic
            # sales" is preferred over "zero rated sales" on a label carrying
            # both, rather than whichever was declared first.
            if alias_words and alias_words <= label_words and len(alias_words) > best_size:
                best, best_size = box, len(alias_words)
    return best


def _match_box(label: str) -> VatBox | None:
    """The box a label names: written out in full, or as its number."""
    cleaned = normalise_header(label)
    if not cleaned:
        return None
    for box in VAT_BOXES:
        if any(cleaned == normalise_header(alias) for alias in BOX_ALIASES[box.key]):
            return box
    return _match_by_words(label)


#: Column roles a return's header may name, most specific first. Matched on
#: whole words, so "taxable amount" is a value column and not a tax one.
_HEADER_ROLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rate", ("rate", "percentage", "percent", "النسبة", "نسبة")),
    # Ahead of "amount": this column is headed "Adjustment" and is a correction
    # to the value, not the value. Read as the value it would replace it.
    (
        "adjustment",
        ("adjustment", "adjustments", "correction", "corrections", "تعديل", "تصحيح"),
    ),
    ("vat", ("vat", "tax", "الضريبة")),
    ("amount", ("amount", "value", "net", "base", "المبلغ", "القيمة")),
)

#: A rate is never within this multiple of the figure it is charged on, so a
#: small number beside a large one on the same row is a rate and not a VAT.
_RATE_MARGIN = Decimal("100")


def _role_of(cell: object) -> str | None:
    """Which column role a header cell names, if any."""
    words = set(normalise_header(cell).split())
    if not words:
        return None
    for role, terms in _HEADER_ROLES:
        if words & set(terms):
            return role
    return None


def _label_column(rows: list[list[object]]) -> int:
    """The column the box names are written in.

    Found by trying each column and counting how many of its cells name a box,
    rather than assumed to be the first. A return starts at whatever column the
    preparer began typing in, and a leading blank column is common enough that
    assuming otherwise fails on a real return before it fails on a contrived one.
    """
    width = max((len(row) for row in rows), default=0)
    best, best_score = 0, 0
    for column in range(width):
        score = sum(
            1 for row in rows if column < len(row) and _match_by_words(to_text(row[column]) or "") is not None
        )
        if score > best_score:
            best, best_score = column, score
    return best


def _number_column(rows: list[list[object]], *, label_column: int) -> int | None:
    """The column holding the ZATCA box numbers, when the form carries them.

    A column qualifies when most of what it holds reads as a box number and it
    covers a fair part of the form. An amount column does not qualify:
    1565217.4 is not a box number, and a column of them scores nothing.
    """
    width = max((len(row) for row in rows), default=0)
    best, best_score = None, 0
    for column in range(width):
        if column == label_column:
            continue
        values = [row[column] for row in rows if column < len(row) and row[column] is not None]
        if not values:
            continue
        recognised = [code for code in (_code_of(value) for value in values) if code is not None]
        if len(recognised) >= 6 and len(recognised) >= len(values) * 0.6:
            score = len(set(recognised))
            if score > best_score:
                best, best_score = column, score
    return best


def _find_header(rows: list[list[object]], *, scan: int = 12) -> dict[str, int] | None:
    """The row naming the columns, when the return carries one.

    A header names at least two roles and holds no figures - that second
    condition is what keeps a box row whose label happens to read like a header
    from being taken for one.
    """
    for row in rows[:scan]:
        if any(money(cell) is not None for cell in row):
            continue
        roles: dict[str, int] = {}
        for column, cell in enumerate(row):
            role = _role_of(cell)
            if role is not None and role not in roles:
                roles[role] = column
        if len(roles) >= 2 and ("amount" in roles or "vat" in roles):
            return roles
    return None


def _looks_like_a_rate(value: Decimal, row: dict[int, Decimal]) -> bool:
    """Whether one cell is a rate rather than an amount.

    Rates are written either as a fraction or as a whole percentage, and either
    way they are tiny beside the figure they are charged on. The comparison
    against the rest of the row is what protects a genuinely small return: VAT
    of 15.00 on sales of 100.00 is not a rate, because nothing on that row is a
    hundred times larger.
    """
    if value <= 0:
        return False
    if value >= 1 and (value != value.to_integral_value() or value > 100):
        return False
    return any(other >= value * _RATE_MARGIN for other in row.values())


def _rate_columns(pending: list[dict[int, Decimal]]) -> set[int]:
    """Columns that hold a rate on every row where they hold anything.

    Judged over the whole sheet rather than per row. One line can be ambiguous -
    a zero-rated box reads 0.00 either way - but a column carrying 0.15 and 0.05
    down a return is a rate, and the sheet is what says so.
    """
    seen: dict[int, list[bool]] = {}
    for row in pending:
        # A nil box carries a rate beside nothing at all. There is no comparison
        # to make on such a line, so it abstains rather than voting against - one
        # nil line would otherwise clear a whole column of suspicion.
        if sum(1 for value in row.values() if value != 0) < 2:
            continue
        for column, value in row.items():
            if value == 0:
                continue  # A zero argues for neither reading.
            seen.setdefault(column, []).append(_looks_like_a_rate(value, row))
    return {column for column, verdicts in seen.items() if verdicts and all(verdicts)}


def parse_vat_return(data: bytes, sheet_name: str | None = None) -> ParsedVatReturn:
    sheet, rows = read_sheet(data, sheet_name)
    parsed = ParsedVatReturn(sheet_name=sheet)
    header = _find_header(rows)

    # Where the five roles are on this particular sheet, before any figure is
    # read. None of them is assumed: the label is not always first, the box
    # number is not always beside it, and the VAT is not always last.
    label_column = _label_column(rows)
    number_column = _number_column(rows, label_column=label_column)
    parsed.label_column = label_column
    parsed.number_column = number_column
    parsed.header_columns = dict(header) if header else {}

    # Columns that are one of the located roles are never read as a figure by
    # position: the box number is a number, and would otherwise be taken for
    # the amount on every row of the form.
    structural = {label_column} | ({number_column} if number_column is not None else set())
    if header and "adjustment" in header:
        structural.add(header["adjustment"])

    # Gathered first, because which column is the VAT is a property of the
    # sheet and cannot be settled a row at a time.
    pending: list[tuple[VatBox, int, str, dict[int, Decimal]]] = []
    #: Each pending row's own number, adjustment and rate cell, by its index
    #: in `pending` - read off the row while it is in hand.
    extras: list[tuple[str, Decimal | None, object]] = []

    for index, row in enumerate(rows, start=1):
        if is_blank_row(row):
            continue

        label = to_text(row[label_column]) if label_column < len(row) else None

        # Period lines sit above the boxes, and the marker is not always in the
        # first cell - "VAT Return | Period from | <date> | to | <date>".
        row_text = " ".join(str(cell) for cell in row if isinstance(cell, str)).lower()
        if "period" in row_text or "from" in row_text:
            dates = [to_date(cell) for cell in row if to_date(cell)]
            if dates:
                parsed.period_from = parsed.period_from or dates[0]
                parsed.period_to = dates[-1]
                continue

        # The number first: it is the same identifier in Arabic and English,
        # and it does not care how the line was worded.
        box = None
        if number_column is not None and number_column < len(row):
            code = _code_of(row[number_column])
            if code is not None:
                box = BOXES_BY_CODE[code]
        if box is None:
            box = _match_box(label or "")

        if box is None:
            has_figures = any(
                money(cell) is not None for column, cell in enumerate(row) if column != label_column
            )
            if label and not has_figures:
                continue  # A heading or note, not a box row.
            if label:
                parsed.unmatched_rows.append(label)
            continue

        cells = {
            column: money(cell)
            for column, cell in enumerate(row)
            if column not in structural and money(cell) is not None
        }
        pending.append((box, index, label or box.label, cells))
        code = (
            _line_code_of(row[number_column])
            if number_column is not None and number_column < len(row)
            else ""
        )
        adjustment_column = header.get("adjustment") if header else None
        adjustment = (
            money(row[adjustment_column])
            if adjustment_column is not None and adjustment_column < len(row)
            else None
        )
        rate_column = header.get("rate") if header else None
        rate_cell = row[rate_column] if rate_column is not None and rate_column < len(row) else None
        extras.append((code, adjustment, rate_cell))

    skip = set() if header else _rate_columns([cells for _, _, _, cells in pending])

    for (box, index, label, cells), (code, adjustment, rate_cell) in zip(pending, extras, strict=True):
        amount, vat = _figures(box, cells, header, skip)
        line = _line(code, label, amount, adjustment, vat, rate_cell, cells, skip, index)
        existing = parsed.boxes.get(box.key)
        if existing is None:
            parsed.boxes[box.key] = BoxValue(
                box=box, amount=amount, vat=vat, row_number=index, raw_label=label, lines=[line]
            )
            continue
        # A form that splits the box across sub-rows reports the box as their
        # sum. The first row keeps the line number, so a finding still points
        # at where the figure came from.
        existing.amount = _add(existing.amount, amount)
        existing.vat = _add(existing.vat, vat)
        existing.component_rows.append(index)
        existing.lines.append(line)

    if not parsed.boxes:
        parsed.error = _nothing_recognised(parsed)
    return parsed


#: How many of the lines it could not place are quoted back. Enough to see what
#: the sheet is; not so many that the message becomes the sheet.
_QUOTED = 6


def _nothing_recognised(parsed: ParsedVatReturn) -> str:
    """The failure, said in terms of what was read.

    "No VAT return boxes were recognised" is true and useless: it does not say
    which worksheet was read, or what was on it, so an auditor who assigned the
    wrong tab of a return workbook - the cover sheet, the annex, a summary the
    preparer added - cannot tell that from a return the parser genuinely could
    not follow. The lines are quoted back verbatim, in whatever language they
    are written in, because which of the two it is is the auditor's to decide
    and nothing here can decide it for them.
    """
    where = f" on '{parsed.sheet_name}'" if parsed.sheet_name else ""
    if not parsed.unmatched_rows:
        # Stated this way because it is what the absence actually proves: a row
        # with a label and no figures is a heading, a row with figures and no
        # label is not a box line, and neither was found. Saying "no figures"
        # would be claiming something about the sheet that was never tested.
        return (
            f"No VAT return boxes were recognised{where}. No line on it carried both a label "
            "and a figure. Check the right worksheet is assigned to this slot."
        )
    quoted = ", ".join(parsed.unmatched_rows[:_QUOTED])
    more = len(parsed.unmatched_rows) - _QUOTED
    tail = f", and {more} more" if more > 0 else ""
    return (
        f"No VAT return boxes were recognised{where}. "
        f"{len(parsed.unmatched_rows)} line(s) carrying figures were read and none named a box: "
        f"{quoted}{tail}. A return is identified by its box numbers or its box names, so check "
        "the right worksheet is assigned to this slot."
    )


def _line(
    code: str,
    label: str,
    amount: Decimal | None,
    adjustment: Decimal | None,
    vat: Decimal | None,
    rate_cell: object,
    cells: dict[int, Decimal],
    skip: set[int],
    index: int,
) -> ReturnLine:
    """One row as a line of its box, with the rate it states and where it says it."""
    rate, source = _rate_in_cell(rate_cell), "column"
    if rate is None and skip:
        # A rate column the sheet did not head, found by its values.
        stated = [cells[column] for column in sorted(skip) if column in cells]
        rate = _rate_in_cell(stated[0]) if stated else None
    if rate is None:
        rate, source = _rate_in_label(label), "label"
    return ReturnLine(
        code=code,
        label=label,
        amount=amount,
        adjustment=adjustment,
        vat=vat,
        rate=rate,
        rate_source=source if rate is not None else "",
        row_number=index,
    )


def _add(left: Decimal | None, right: Decimal | None) -> Decimal | None:
    """Sums two sub-rows, treating an absent figure as nothing to add."""
    if left is None:
        return right
    if right is None:
        return left
    return left + right


def _figures(
    box: VatBox, cells: dict[int, Decimal], header: dict[str, int] | None, skip: set[int]
) -> tuple[Decimal | None, Decimal | None]:
    """The value and the VAT for one box row.

    By name where the sheet named its columns, by position where it did not -
    over the columns that survived the rate check, so an unasked-for column is
    not read either way.
    """
    if header is not None:
        amount = cells.get(header["amount"]) if "amount" in header else None
        vat = cells.get(header["vat"]) if "vat" in header else None
    else:
        numbers = [value for column, value in sorted(cells.items()) if column not in skip]
        amount = numbers[0] if numbers else None
        vat = numbers[1] if len(numbers) > 1 else None

    # Computation boxes report a single VAT figure, not a value and a VAT.
    #
    # Which column it is written in is the form's choice, and both are used. A
    # return taking the first column it found read "net VAT due" as 0.00 off a
    # form that writes 0 under Applied Amount and 67,500.00 under VAT amount -
    # so the box was reported as unstated, the comparisons needing it declined,
    # and the taxpayer was raised a Critical for leaving it blank.
    #
    # The box's figure is tax, so the VAT column is preferred where it carries
    # one. A zero beside a figure is the empty cell written out, in whichever
    # column it falls; two different non-zero figures is a form this cannot
    # read either way, and the tax column is the one the box is about.
    if not box.has_vat and box.section.value == "COMPUTATION":
        stated = [value for value in (vat, amount) if value is not None]
        figure = next((value for value in stated if value != 0), None)
        return None, figure if figure is not None else (stated[0] if stated else None)
    return amount, vat
