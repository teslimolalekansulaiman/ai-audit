"""Parsing a VAT return workbook into box values.

Rows are matched to the box schema by label or box number; the first two
numeric cells after the label are read as the value and the VAT amount. What
could not be matched is reported rather than dropped.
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


def parse_vat_return(data: bytes, sheet_name: str | None = None) -> ParsedVatReturn:
    sheet, rows = read_sheet(data, sheet_name)
    parsed = ParsedVatReturn(sheet_name=sheet)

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

        numbers = [money(cell) for cell in row[1:]]
        numbers = [n for n in numbers if n is not None]
        amount = numbers[0] if numbers else None
        vat = numbers[1] if len(numbers) > 1 else None

        # Computation boxes report a single VAT figure, not a value and a VAT.
        if not box.has_vat and box.section.value == "COMPUTATION":
            amount, vat = None, numbers[0] if numbers else None

        parsed.boxes[box.key] = BoxValue(
            box=box, amount=amount, vat=vat, row_number=index, raw_label=label or box.label
        )

    if not parsed.boxes:
        parsed.error = "No VAT return boxes were recognised in this workbook."
    return parsed
