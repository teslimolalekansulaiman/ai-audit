"""Parsing a sales or purchase register into typed rows.

Every monetary cell becomes an exact Decimal, the raw cell value is retained
beside it so a parse can be audited, and rows that are not invoices - blanks,
subtotals, trailing notes - are recorded as skipped rather than silently read
as transactions.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import implied_rate, total
from .canonical import schema_for
from .mapping import ColumnMatch
from .tabular import ParsedTable, SkippedRow, parse_table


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

    #: How the file says the supply was treated. Without it a zero-rated line
    #: and an exempt line are the same row, and they attract different rules.
    supply_category: str | None = None
    #: The rate as stated, which is not the rate the arithmetic implies. The
    #: gap between the two is what separates a wrong rate from a wrong base.
    vat_rate: Decimal | None = None
    payment_status: str | None = None
    #: Purchases: whether the input VAT was claimed, how much was not, and
    #: where it was posted. None means the file did not say, which is distinct
    #: from a stated no.
    recoverable_flag: bool | None = None
    non_recoverable_amount: Decimal | None = None
    gl_account: str | None = None

    #: How much was supplied and in what unit, where the file says. A line of
    #: ten units at a hundred each and a line of one at a thousand are the same
    #: money and different transactions, and without these they are one row.
    quantity: Decimal | None = None
    unit_of_measure: str | None = None
    #: Whatever a column headed "type" said, kept under its own name. It may be
    #: the VAT treatment and it may be what kind of thing was supplied; reading
    #: it as the first when it is the second would feed a product class into
    #: every rate check, so nothing reads it until somebody says what it is.
    line_type: str | None = None

    #: The currency the line was invoiced in, the rate it was converted at,
    #: and its figures before conversion, where the file carries them.
    invoice_currency: str | None = None
    exchange_rate: Decimal | None = None
    foreign_net_amount: Decimal | None = None
    foreign_vat: Decimal | None = None
    #: Where the other party is, as the file states it.
    counterparty_country: str | None = None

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
class ParsedRegister:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    matches: list[ColumnMatch]
    missing_fields: list[str]
    rows: list[RegisterRow]
    skipped: list[SkippedRow]
    error: str | None = None
    #: What the mapper bound, kept so the sheet can record it and an auditor can
    #: see - and change - which column became which field.
    mapping: object | None = None
    #: The line where a second table begins, where the sheet carries one.
    #:
    #: Carried as a figure as well as in the skipped rows' reasons, because
    #: "this sheet holds more than one table" is a fact about the file that
    #: something has to be able to test, and reading it back out of prose is
    #: not testing it.
    second_table_row: int | None = None

    @property
    def invoice_count(self) -> int:
        return len(self.rows)

    @property
    def unmapped_columns(self) -> list[str]:
        """Headers the sheet carried that no canonical field was bound to."""
        return list(getattr(self.mapping, "unmapped_headers", ()) or ())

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


def parse_register(
    data: bytes,
    kind: DocumentKind,
    sheet_name: str | None = None,
    *,
    profile: dict[str, int | None] | None = None,
) -> ParsedRegister:
    """Parses a register workbook. Never raises for bad content - reports it.

    The reading itself is done by the shared tabular parser, so a register, a
    bank statement and a trial balance are all bound to their canonical fields
    by exactly one piece of code. What is left here is what is specific to a
    register: credit-note direction, the implied rate, and the period totals.
    """
    table = parse_table(data, kind, sheet_name, profile=profile)
    return from_table(table)


def from_table(table: ParsedTable) -> ParsedRegister:
    """A register built from an already-parsed table."""
    if not table.ok:
        return ParsedRegister(
            kind=table.kind,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            matches=_matches(table),
            missing_fields=_missing(table),
            rows=[],
            skipped=[SkippedRow(s.row_number, s.reason) for s in table.skipped],
            error=table.error,
            mapping=table.mapping,
            second_table_row=table.second_table_row,
        )

    rows = []
    for record in table.rows:
        amount = record.get("amount_excl_vat")
        vat = record.get("vat_charged")
        rows.append(
            RegisterRow(
                row_number=record.row_number,
                invoice_number=record.get("invoice_number"),
                original_invoice_number=record.get("original_invoice_number"),
                invoice_date=record.get("invoice_date"),
                counterparty_tax_id=record.get("counterparty_tax_id"),
                counterparty_name=record.get("counterparty_name"),
                description=record.get("description"),
                amount_excl_vat=amount,
                vat_charged=vat,
                total_incl_vat=record.get("total_incl_vat"),
                implied_vat_rate=implied_rate(amount, vat),
                supply_category=record.get("supply_category"),
                vat_rate=record.get("vat_rate"),
                payment_status=record.get("payment_status"),
                recoverable_flag=record.get("recoverable_flag"),
                non_recoverable_amount=record.get("non_recoverable_amount"),
                gl_account=record.get("gl_account"),
                quantity=record.get("quantity"),
                unit_of_measure=record.get("unit_of_measure"),
                line_type=record.get("line_type"),
                invoice_currency=record.get("invoice_currency"),
                exchange_rate=record.get("exchange_rate"),
                foreign_net_amount=record.get("foreign_net_amount"),
                foreign_vat=record.get("foreign_vat"),
                counterparty_country=record.get("counterparty_country"),
                raw=dict(record.raw),
            )
        )

    return ParsedRegister(
        kind=table.kind,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        matches=_matches(table),
        missing_fields=_missing(table),
        rows=rows,
        skipped=[SkippedRow(s.row_number, s.reason) for s in table.skipped],
        mapping=table.mapping,
        second_table_row=table.second_table_row,
    )


def _matches(table: ParsedTable) -> list[ColumnMatch]:
    """The bindings, in the shape the pack card already reads."""
    if table.mapping is None:
        return []
    return [
        ColumnMatch(
            field=binding.field,
            column_index=binding.column_index,
            source_header=binding.header,
            confidence=binding.confidence,
        )
        for binding in table.mapping.bindings
        if binding.column_index is not None
    ]


def _missing(table: ParsedTable) -> list[str]:
    """Fields nothing in the sheet could be bound to.

    Required ones have already stopped the parse; what is listed here is the
    optional ones, which is a statement about which rules will not run rather
    than a fault in the file.
    """
    if table.mapping is None:
        return []
    # A field the template in use does not carry is not a gap: reporting it
    # every time would put four permanent entries on a screen whose whole
    # purpose is to say what is unusual about this file.
    unexpected = {f.name for f in schema_for(table.kind) if not f.expected}
    return [b.field for b in table.mapping.bindings if b.column_index is None and b.field not in unexpected]
