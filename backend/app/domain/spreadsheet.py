"""Validation and inspection of uploaded Excel workbooks.

Auditors attach the taxpayer's spreadsheets to a case, so a file is accepted
only if it genuinely opens as a workbook - an extension check alone would let a
renamed or corrupt file sit in the evidence trail looking valid.
"""

import hashlib
import zipfile
from dataclasses import dataclass
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

#: Per-file ceiling. Audit spreadsheets are large but not unbounded, and the
#: bytes live in Postgres.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

#: openpyxl reads the OOXML formats only; legacy .xls is rejected with guidance.
ALLOWED_EXTENSIONS = (".xlsx", ".xlsm")

EXCEL_CONTENT_TYPES = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroEnabled.12",
)


class SpreadsheetError(ValueError):
    """The upload is not an Excel workbook this platform can accept."""


@dataclass(frozen=True, slots=True)
class WorkbookInfo:
    """What the attachment list shows about a file."""

    sheet_names: tuple[str, ...]
    #: Total populated rows across every sheet, for a sense of scale.
    total_rows: int


def _check_extension(filename: str) -> None:
    lowered = (filename or "").lower()
    if lowered.endswith(".xls"):
        raise SpreadsheetError(
            f"'{filename}' is a legacy .xls workbook. Save it as .xlsx and attach it again."
        )
    if not lowered.endswith(ALLOWED_EXTENSIONS):
        allowed = " or ".join(ALLOWED_EXTENSIONS)
        raise SpreadsheetError(f"'{filename}' is not an Excel workbook. Attach a {allowed} file.")


def inspect_workbook(filename: str, data: bytes) -> WorkbookInfo:
    """Validates the upload and reports its sheets. Raises :class:`SpreadsheetError`."""
    _check_extension(filename)

    if not data:
        raise SpreadsheetError(f"'{filename}' is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise SpreadsheetError(f"'{filename}' exceeds the {limit_mb} MB limit for a single workbook.")

    try:
        # read_only keeps large workbooks off the heap; data_only reads cached
        # formula results rather than the formulas themselves.
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    # .xlsx is a zip container, so a truncated or corrupt upload surfaces as
    # BadZipFile rather than an openpyxl error.
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError, ValueError, TypeError) as error:
        raise SpreadsheetError(
            f"'{filename}' could not be opened as an Excel workbook. It may be corrupt or password-protected."
        ) from error

    try:
        sheet_names = tuple(workbook.sheetnames)
        total_rows = sum(sheet.max_row or 0 for sheet in workbook.worksheets)
    finally:
        workbook.close()

    if not sheet_names:
        raise SpreadsheetError(f"'{filename}' contains no worksheets.")

    return WorkbookInfo(sheet_names=sheet_names, total_rows=total_rows)


def checksum(data: bytes) -> str:
    """SHA-256 of the file, used to reject the same workbook attached twice."""
    return hashlib.sha256(data).hexdigest()
