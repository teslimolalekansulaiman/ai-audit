"""Parsing a sales or purchase register into typed rows.

Every monetary cell becomes an exact Decimal, the raw cell value is retained
beside it so a parse can be audited, and rows that are not invoices - blanks,
subtotals, trailing notes - are recorded as skipped rather than silently read
as transactions.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import implied_rate, money, total
from .mapping import ColumnMatch, find_header_row, match_columns
from .workbook import is_blank_row, read_sheet, to_date, to_text

#: Words that mark a summary line rather than an invoice.
_SUBTOTAL_MARKERS = re.compile(r"\b(total|subtotal|sum|grand total|الإجمالي|المجموع)\b", re.IGNORECASE)


@dataclass(slots=True)
class RegisterRow:
    row_number: int
    invoice_number: str | None = None
    #: The invoice this line adjusts, where it adjusts one.
    original_invoice_number: str | None = None
    invoice_date: date | None = None
    counterparty_tax_id: str | None = None
    counterparty_name: str | None = None
    description: str | None = None
    amount_excl_vat: Decimal | None = None
    vat_charged: Decimal | None = None
    total_incl_vat: Decimal | None = None
    implied_vat_rate: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def is_credit_note(self) -> bool:
        """Whether this line adjusts an earlier supply rather than making one."""
        return bool(self.original_invoice_number)

    def _signed(self, value: Decimal | None) -> Decimal | None:
        """What this line contributes to the period, whatever sign it carries.

        Both conventions are in use: some systems write a credit note negative,
        others keep the sign in a document-type column and write the figures
        positive. A note reduces the period either way, and one already written
        negatively must not be negated a second time.
        """
        if value is None or not self.is_credit_note:
            return value
        return -abs(value)

    @property
    def contributes_amount(self) -> Decimal | None:
        return self._signed(self.amount_excl_vat)

    @property
    def contributes_vat(self) -> Decimal | None:
        return self._signed(self.vat_charged)

    @property
    def contributes_gross(self) -> Decimal | None:
        return self._signed(self.total_incl_vat)


@dataclass(slots=True)
class SkippedRow:
    row_number: int
    reason: str


@dataclass(slots=True)
class ParsedRegister:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    matches: list[ColumnMatch]
    missing_fields: list[str]
    rows: list[RegisterRow]
    skipped: list[SkippedRow]
    error: str | None = None

    @property
    def invoice_count(self) -> int:
        return len(self.rows)

    @property
    def total_amount(self) -> Decimal:
        """What the population comes to, with adjustments reducing it."""
        return total(row.contributes_amount for row in self.rows)

    @property
    def total_vat(self) -> Decimal:
        return total(row.contributes_vat for row in self.rows)

    @property
    def total_gross(self) -> Decimal:
        return total(row.contributes_gross for row in self.rows)

    @property
    def period(self) -> tuple[date | None, date | None]:
        dates = sorted(row.invoice_date for row in self.rows if row.invoice_date)
        return (dates[0], dates[-1]) if dates else (None, None)


def parse_register(data: bytes, kind: DocumentKind, sheet_name: str | None = None) -> ParsedRegister:
    """Parses a register workbook. Never raises for bad content - reports it."""
    sheet, rows = read_sheet(data, sheet_name)
    header_index = find_header_row(rows, kind)

    if header_index is None:
        return ParsedRegister(
            kind=kind,
            sheet_name=sheet,
            header_row=None,
            matches=[],
            missing_fields=[],
            rows=[],
            skipped=[],
            error="No recognisable header row was found in the first 12 rows. "
            "Check the sheet, or map the columns manually.",
        )

    matches, missing = match_columns(rows[header_index], kind)
    by_field = {m.field: m.column_index for m in matches}

    def cell(row: list[object], name: str) -> object:
        index = by_field.get(name)
        return row[index] if index is not None and index < len(row) else None

    parsed: list[RegisterRow] = []
    skipped: list[SkippedRow] = []

    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if is_blank_row(row):
            continue

        invoice_number = to_text(cell(row, "invoice_number"))
        amount = money(cell(row, "amount_excl_vat"))
        vat = money(cell(row, "vat_charged"))
        gross = money(cell(row, "total_incl_vat"))
        has_money = any(v is not None for v in (amount, vat, gross))

        # A summary line carries amounts but no invoice identity, or says so.
        joined = " ".join(str(c) for c in row if c is not None)
        if has_money and (not invoice_number or _SUBTOTAL_MARKERS.search(invoice_number or "")):
            if _SUBTOTAL_MARKERS.search(joined) or not invoice_number:
                skipped.append(SkippedRow(offset, "Looks like a subtotal or summary line, not an invoice."))
                continue
        if not has_money and not invoice_number:
            skipped.append(SkippedRow(offset, "No invoice reference and no amounts."))
            continue

        record = RegisterRow(
            row_number=offset,
            invoice_number=invoice_number,
            original_invoice_number=to_text(cell(row, "original_invoice_number")),
            invoice_date=to_date(cell(row, "invoice_date")),
            counterparty_tax_id=to_text(cell(row, "counterparty_tax_id")),
            counterparty_name=to_text(cell(row, "counterparty_name")),
            description=to_text(cell(row, "description")),
            amount_excl_vat=amount,
            vat_charged=vat,
            total_incl_vat=gross,
            implied_vat_rate=implied_rate(amount, vat),
            raw={name: str(cell(row, name)) for name in by_field if cell(row, name) is not None},
        )
        parsed.append(record)

    return ParsedRegister(
        kind=kind,
        sheet_name=sheet,
        header_row=header_index,
        matches=matches,
        missing_fields=missing,
        rows=parsed,
        skipped=skipped,
    )
