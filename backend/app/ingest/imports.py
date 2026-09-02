"""Parsing a register of customs import declarations.

The reading itself is the shared mapper-driven parser, exactly as it is for a
register, a bank statement or a trial balance. What lives here is what a customs
declaration means once read: that a declaration is identified by its number
rather than by an invoice, that its value is what customs assessed rather than
what a supplier charged, and that a weight is a quantity and not money.

Two things are deliberately not done here.

**No VAT is inferred.** A customs export that carries no VAT column has not
stated that no VAT was paid at the border, and computing 15% of the value to
fill the gap would manufacture a figure the auditor would then reconcile against
their return. The field is reported absent and the checks that need it say so.

**No sign or currency convention is assumed.** The value is read as written. A
register of returned goods is a register of returned goods, not a file to be
corrected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import total
from .tabular import ParsedTable, SkippedRow, parse_table


@dataclass(slots=True)
class ImportDeclaration:
    """One line of an import register, as the engine holds it."""

    row_number: int
    declaration_number: str | None = None
    provisional_number: str | None = None
    declaration_date: date | None = None
    importer_name: str | None = None
    importer_vatin: str | None = None
    origin_country: str | None = None
    destination_country: str | None = None
    description: str | None = None
    hs_code: str | None = None
    gross_weight: Decimal | None = None
    net_weight: Decimal | None = None
    customs_value: Decimal | None = None
    customs_duty: Decimal | None = None
    import_vat: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        """What an exception about this line should cite."""
        return self.declaration_number or self.provisional_number or f"row {self.row_number}"


@dataclass(slots=True)
class ParsedImportRegister:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    declarations: list[ImportDeclaration] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    #: Canonical fields no column could be bound to. What the file did not give.
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file gave that the schema has no field for. The other
    #: direction, and the one nothing used to report.
    unmapped_columns: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def declaration_count(self) -> int:
        return len(self.declarations)

    @property
    def total_value(self) -> Decimal:
        return total(line.customs_value for line in self.declarations)

    @property
    def total_vat(self) -> Decimal:
        """Import VAT as stated. Zero where the file carries no VAT column.

        A caller must read this beside ``missing_fields``: nothing stated and
        nothing paid are the same number and different facts.
        """
        return total(line.import_vat for line in self.declarations)

    @property
    def total_duty(self) -> Decimal:
        return total(line.customs_duty for line in self.declarations)

    @property
    def period(self) -> tuple[date | None, date | None]:
        dates = sorted(line.declaration_date for line in self.declarations if line.declaration_date)
        return (dates[0], dates[-1]) if dates else (None, None)


def parse_import_register(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int] | None = None
) -> ParsedImportRegister:
    """Parses one sheet of import declarations. Never raises for bad content."""
    table = parse_table(data, DocumentKind.CUSTOMS_IMPORT, sheet_name, profile=profile)
    return from_table(table)


def from_table(table: ParsedTable) -> ParsedImportRegister:
    """An import register built from an already-parsed table."""
    if not table.ok:
        return ParsedImportRegister(
            kind=DocumentKind.CUSTOMS_IMPORT,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            skipped=list(table.skipped),
            unmapped_columns=table.unmapped_columns,
            error=table.error,
        )

    declarations = [
        ImportDeclaration(
            row_number=record.row_number,
            declaration_number=record.get("declaration_number"),
            provisional_number=record.get("provisional_number"),
            declaration_date=record.get("declaration_date"),
            importer_name=record.get("importer_name"),
            importer_vatin=record.get("importer_vatin"),
            origin_country=record.get("origin_country"),
            destination_country=record.get("destination_country"),
            description=record.get("description"),
            hs_code=record.get("hs_code"),
            gross_weight=record.get("gross_weight"),
            net_weight=record.get("net_weight"),
            customs_value=record.get("customs_value"),
            customs_duty=record.get("customs_duty"),
            import_vat=record.get("import_vat"),
            raw=dict(record.raw),
        )
        for record in table.rows
    ]

    return ParsedImportRegister(
        kind=DocumentKind.CUSTOMS_IMPORT,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        declarations=declarations,
        skipped=list(table.skipped),
        missing_fields=[b.field for b in table.mapping.bindings if b.column_index is None],
        unmapped_columns=table.unmapped_columns,
    )
