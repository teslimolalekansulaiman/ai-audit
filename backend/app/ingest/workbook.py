"""Reading cells out of an uploaded workbook or delimited file.

A CSV is presented as a single-sheet workbook so that everything above this
layer - detection, mapping, parsing - is written once. Accounting systems export
CSV as readily as xlsx, and often more readily for a large register, so refusing
it would push the auditor into a conversion step where a date silently becomes
a serial number.
"""

import csv
import io
from datetime import date, datetime
from io import BytesIO

from openpyxl import load_workbook

#: Extensions read as delimited text rather than as a workbook.
DELIMITED = (".csv", ".tsv", ".txt")

#: Bytes sniffed to work out the delimiter and the encoding.
_SNIFF = 64 * 1024

#: Date formats seen in registers exported from accounting systems.
#:
#: Two-digit years are last of their shape and day-first only. A register that
#: writes 27/12/25 means the 27th, and the day-first reading is the one already
#: preferred for four-digit years above; adding the month-first variant would
#: make 03/04/25 ambiguous in a way nothing downstream could detect.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d.%m.%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%y",
)

#: Below this a parsed year is not a Gregorian date the file meant.
#:
#: Customs declarations are filed under the Hijri calendar and exported beside
#: their Gregorian date, so 1447/07/07 turns up in a date-shaped column. Read as
#: a Gregorian year that is 1447 AD - six centuries before the period under
#: audit - and every cut-off check would compare against it without a word. The
#: text is still there in the raw cell and in the Hijri field the schema
#: declares; what this stops is a Hijri date silently becoming a Gregorian one.
_EARLIEST_YEAR = 1900


def is_delimited(data: bytes) -> bool:
    """Whether these bytes are delimited text rather than a workbook.

    Read from the content because this is reached with bytes and no name. The
    upload path decides on the extension instead, so a file the auditor named
    .xlsx is never quietly read as text; by the time anything gets here the
    file has already been accepted as one or the other.
    """
    return not data.startswith(b"PK\x03\x04")


def read_delimited(data: bytes, *, max_rows: int | None = None) -> tuple[str, list[list[object]]]:
    """Reads a CSV or TSV as if it were a one-sheet workbook.

    Every cell comes back as text, which the type coercion in the parser then
    handles - the same coercion a workbook's cells go through, since a
    spreadsheet stores plenty of numbers as text too.
    """
    text = _decode(data)
    sample = text[:_SNIFF]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        # A single-column file has no delimiter to find, which is not an error.
        dialect = csv.excel

    rows: list[list[object]] = []
    for index, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if max_rows is not None and index >= max_rows:
            break
        rows.append([cell if cell != "" else None for cell in row])
    return "Sheet1", rows


def _decode(data: bytes) -> str:
    """Text from bytes, trying the encodings Arabic exports actually use."""
    for encoding in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_sheet(
    data: bytes, sheet_name: str | None = None, *, max_rows: int | None = None
) -> tuple[str, list[list[object]]]:
    """Returns the sheet name and its cells. Reads values, not formulas."""
    if is_delimited(data):
        return read_delimited(data, max_rows=max_rows)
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
    if is_delimited(data):
        return ["Sheet1"]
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
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        return parsed if parsed.year >= _EARLIEST_YEAR else None
    return None


def to_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def is_blank_row(row: list[object]) -> bool:
    return all(cell is None or (isinstance(cell, str) and not cell.strip()) for cell in row)
