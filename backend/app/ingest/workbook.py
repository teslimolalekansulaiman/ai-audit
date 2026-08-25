"""Reading cells out of an uploaded workbook."""

from datetime import date, datetime
from io import BytesIO

from openpyxl import load_workbook

#: Date formats seen in registers exported from accounting systems.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d.%m.%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
)


def read_sheet(
    data: bytes, sheet_name: str | None = None, *, max_rows: int | None = None
) -> tuple[str, list[list[object]]]:
    """Returns the sheet name and its cells. Reads values, not formulas."""
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = (
            workbook[sheet_name]
            if sheet_name and sheet_name in workbook.sheetnames
            else workbook.worksheets[0]
        )
        rows: list[list[object]] = []
        for index, row in enumerate(sheet.iter_rows(values_only=True)):
            if max_rows is not None and index >= max_rows:
                break
            rows.append(list(row))
        return sheet.title, rows
    finally:
        workbook.close()


def sheet_names(data: bytes) -> list[str]:
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def to_date(value: object) -> date | None:
    """Parses a cell into a date. openpyxl gives datetimes for real date cells."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def to_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def is_blank_row(row: list[object]) -> bool:
    return all(cell is None or (isinstance(cell, str) and not cell.strip()) for cell in row)
