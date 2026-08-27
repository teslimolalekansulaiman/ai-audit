"""Parsing a VAT return workbook into box values.

Rows are matched to the box schema by label or box number. Which cell on the
row is the value and which is the VAT is then decided in the safest way the
sheet allows, because a return is a form rather than a table and does not
always carry a header to map.

Where there is a header, the columns are read by name, exactly as a register's
are: a column nobody asked for is never read. Where there is not, position is
all there is - but it is checked before it is believed, because returns
routinely carry a rate between the value and the VAT, and reading a rate as the
VAT understates a taxpayer's output tax to a few halalas. The reconciliation
would then report their entire output VAT as undeclared, which is a fabricated
finding carrying a fabricated amount.

What could not be matched is reported rather than dropped.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.money import money
from ..domain.vat_return import BOX_ALIASES, VAT_BOXES, VatBox
from .mapping import normalise_header
from .workbook import is_blank_row, read_sheet, to_date, to_text


@dataclass(slots=True)
class BoxValue:
    box: VatBox
    amount: Decimal | None
    vat: Decimal | None
    row_number: int
    raw_label: str


@dataclass(slots=True)
class ParsedVatReturn:
    sheet_name: str
    boxes: dict[str, BoxValue] = field(default_factory=dict)
    unmatched_rows: list[str] = field(default_factory=list)
    period_from: date | None = None
    period_to: date | None = None
    error: str | None = None

    def amount(self, key: str) -> Decimal | None:
        entry = self.boxes.get(key)
        return entry.amount if entry else None

    def vat(self, key: str) -> Decimal | None:
        entry = self.boxes.get(key)
        return entry.vat if entry else None

    @property
    def present_keys(self) -> set[str]:
        return set(self.boxes)


def _match_box(label: str) -> VatBox | None:
    cleaned = normalise_header(label)
    if not cleaned:
        return None
    for box in VAT_BOXES:
        for alias in BOX_ALIASES[box.key]:
            alias_clean = normalise_header(alias)
            if cleaned == alias_clean or (len(alias_clean) > 3 and alias_clean in cleaned):
                return box
    return None


#: Column roles a return's header may name, most specific first. Matched on
#: whole words, so "taxable amount" is a value column and not a tax one.
_HEADER_ROLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rate", ("rate", "percentage", "percent", "النسبة", "نسبة")),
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

    # Gathered first, because which column is the VAT is a property of the
    # sheet and cannot be settled a row at a time.
    pending: list[tuple[VatBox, int, str, dict[int, Decimal]]] = []

    for index, row in enumerate(rows, start=1):
        if is_blank_row(row):
            continue

        label = to_text(row[0]) if row else None

        # Period lines sit above the boxes, and the marker is not always in the
        # first cell - "VAT Return | Period from | <date> | to | <date>".
        row_text = " ".join(str(cell) for cell in row if isinstance(cell, str)).lower()
        if "period" in row_text or "from" in row_text:
            dates = [to_date(cell) for cell in row if to_date(cell)]
            if dates:
                parsed.period_from = parsed.period_from or dates[0]
                parsed.period_to = dates[-1]
                continue

        box = _match_box(label or "")
        if box is None:
            if label and not any(money(cell) is not None for cell in row[1:]):
                continue  # A heading or note, not a box row.
            if label:
                parsed.unmatched_rows.append(label)
            continue

        cells = {
            column: money(cell)
            for column, cell in enumerate(row)
            if column >= 1 and money(cell) is not None
        }
        pending.append((box, index, label or box.label, cells))

    skip = set() if header else _rate_columns([cells for _, _, _, cells in pending])

    for box, index, label, cells in pending:
        amount, vat = _figures(box, cells, header, skip)
        parsed.boxes[box.key] = BoxValue(
            box=box, amount=amount, vat=vat, row_number=index, raw_label=label
        )

    if not parsed.boxes:
        parsed.error = "No VAT return boxes were recognised in this workbook."
    return parsed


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
    if not box.has_vat and box.section.value == "COMPUTATION":
        first = amount if amount is not None else vat
        return None, first
    return amount, vat
