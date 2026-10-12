"""A VAT return as a workbook and as a rule reads it, for the tests about the return.

Synthetic throughout: the point is the shape of the form, and no taxpayer's
file should be what a test proves.
"""

from __future__ import annotations

import uuid
from datetime import date
from io import BytesIO

from openpyxl import Workbook

from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.ingest.returns import parse_vat_return
from app.investigation.enums import DatasetKind
from app.rules.registry import ReturnView, RuleContext, return_lines

#: The form's own headings. Given number first; written label first, as the form is.
HEAD = ["No.", "Description", "Applied Amount", "Adjustment", "VAT amount"]

#: A return whose every figure agrees with every other, laid out as the form is:
#: the lines that carry no tax leave the VAT cell empty. Synthetic: the point is
#: the shape of the form, and no taxpayer's file should be what a test proves.
CONSISTENT: list[tuple] = [
    ("1.1", "Standard rated sales %15", 100000.00, 0, 15000.00),
    ("1.2", "Standard rated sales %5", 20000.00, 0, 1000.00),
    ("1.3", "Sales to government bodies", 50000.00, 0, 7500.00),
    ("2", "Private healthcare / education to citizens", 0, 0, None),
    ("3", "Zero rated domestic sales", 30000.00, 0, None),
    ("4", "Exports", 0, 0, None),
    ("5", "Exempt sales", 10000.00, 0, None),
    ("6", "Total sales", 210000.00, 0, 23500.00),
    ("7.1", "Standard rated domestic purchases %15", 60000.00, 0, 9000.00),
    ("7.2", "Standard rated domestic purchases %5", 0, 0, 0),
    ("8", "Imports subject to VAT paid at customs", 40000.00, 0, 6000.00),
    ("9", "Imports subject to VAT accounted for through reverse charge", 0, 0, 0),
    ("10", "Zero rated purchases", 0, 0, None),
    ("11", "Exempt purchases", 5000.00, 0, None),
    ("12", "Total purchases", 105000.00, 0, 15000.00),
    ("13", "Total VAT due for current period", None, None, 8500.00),
    ("14", "Corrections from previous period", None, None, 0),
    ("15", "VAT credit carried forward", None, None, 0),
    ("16", "Net VAT due (or reclaimed)", None, None, 8500.00),
]


def workbook(rows: list[tuple], *, head: list[str] = HEAD) -> bytes:
    """The return as a workbook, its box labels down the first column as a return writes them.

    Rows and the heading are given number first, and written label first.
    """
    book = Workbook()
    sheet = book.active
    sheet.title = "VAT Return"
    sheet.append(["VAT return", "Period from", date(2025, 1, 1), "to", date(2025, 3, 31)])
    sheet.append([head[1], head[0], *head[2:]])
    for row in rows:
        sheet.append([row[1], row[0], *row[2:]])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def changed(rows: list[tuple], code: str, **figures) -> list[tuple]:
    """The same return with one row's figures changed."""
    out = []
    for row in rows:
        if row[0] == code:
            number, label, amount, adjustment, vat = row
            row = (
                number,
                label,
                figures.get("amount", amount),
                figures.get("adjustment", adjustment),
                figures.get("vat", vat),
            )
        out.append(row)
    return out


def view(rows: list[tuple] | None = None) -> ReturnView:
    """The return as a rule reads it, built the way a round builds it."""
    parsed = parse_vat_return(workbook(rows or CONSISTENT))
    return ReturnView(
        dataset_id=uuid.uuid4(),
        amounts={key: box.amount for key, box in parsed.boxes.items()},
        vats={key: box.vat for key, box in parsed.boxes.items()},
        period_from=parsed.period_from,
        period_to=parsed.period_to,
        unread=tuple(parsed.unmatched_rows),
        box_lines={
            key: return_lines([line.to_json() for line in box.lines]) for key, box in parsed.boxes.items()
        },
        adjustments={key: box.adjustment for key, box in parsed.boxes.items()},
    )


def context(rows: list[tuple] | None = None) -> RuleContext:
    return RuleContext(
        datasets={DatasetKind.VAT_RETURN: view(rows)},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=0,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )
