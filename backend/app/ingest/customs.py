"""Parsing a register of customs declarations, in either direction.

The reading itself is the shared mapper-driven parser, exactly as it is for a
register, a bank statement or a trial balance. What lives here is what a customs
declaration means once read: that a declaration is identified by its number
rather than by an invoice, that its value is what customs assessed rather than
what a supplier charged, and that a weight is a quantity and not money.

One parser for both directions. An import declaration and an export declaration
come off the same system and differ in what is charged rather than in how they
are read - so the direction is a parameter, and there is no second copy of this
to drift from the first.

Three things are deliberately not done here.

**No VAT is inferred.** A customs export that carries no VAT column has not
stated that no VAT was paid at the border, and computing 15% of the value to
fill the gap would manufacture a figure the auditor would then reconcile against
their return. The field is reported absent and the checks that need it say so.

**No date is converted.** A declaration filed under the Hijri calendar carries
its Hijri date, and that is kept as the file wrote it. Converting between
calendars here would put a date on the record that no document states.

**No sign or currency convention is assumed.** The value is read as written. A
register of returned goods is a register of returned goods, not a file to be
corrected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import quantise, standard_rate_on, total
from .canonical import schema_for
from .mapper import Mapping
from .tabular import ParsedTable, SkippedRow, parse_table

#: The two directions this reads. Named once so a caller cannot ask for a kind
#: that has no customs schema behind it.
CUSTOMS_KINDS: tuple[DocumentKind, ...] = (DocumentKind.CUSTOMS_IMPORT, DocumentKind.CUSTOMS_EXPORT)


@dataclass(slots=True)
class CustomsDeclaration:
    """One line of a customs register, as the engine holds it."""

    row_number: int
    declaration_number: str | None = None
    provisional_number: str | None = None
    declaration_date: date | None = None
    #: As the file wrote it, in the calendar the file wrote it in.
    hijri_date: str | None = None
    trader_name: str | None = None
    trader_vatin: str | None = None
    origin_country: str | None = None
    destination_country: str | None = None
    description: str | None = None
    hs_code: str | None = None
    invoice_quantity: Decimal | None = None
    invoice_currency: str | None = None
    gross_weight: Decimal | None = None
    net_weight: Decimal | None = None
    customs_value: Decimal | None = None
    #: Imports only. An export is charged neither, and its schema declares neither.
    customs_duty: Decimal | None = None
    import_vat: Decimal | None = None
    #: The VAT due on the declaration, where the extract states it.
    expected_vat: Decimal | None = None
    #: Whether :attr:`customs_value` was derived rather than read: the extract
    #: stated no value, and this is the expected VAT at the standard rate.
    value_derived: bool = False
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        """What an exception about this line should cite."""
        return self.declaration_number or self.provisional_number or f"row {self.row_number}"


@dataclass(slots=True)
class ParsedCustomsRegister:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    declarations: list[CustomsDeclaration] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    #: Canonical fields no column could be bound to. What the file did not give.
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file gave that the schema has no field for. The other
    #: direction, and the one nothing used to report.
    unmapped_columns: list[str] = field(default_factory=list)
    #: How the columns were bound, carried so a binding the mapper could not
    #: settle has a screen to be settled on. A parse that fails for want of a
    #: required column tells the auditor to confirm which column holds it; the
    #: confirmation screen reads this, and without it the instruction named a
    #: remedy that did not exist.
    mapping: Mapping | None = None
    #: The line where a second table begins, where the sheet carries one.
    #:
    #: Carried as a figure as well as in the skipped rows' reasons, because
    #: "this sheet holds more than one table" is a fact about the file that
    #: something has to be able to test, and reading it back out of prose is
    #: not testing it.
    second_table_row: int | None = None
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
    def currencies(self) -> list[str]:
        """Every invoice currency the file states, as it states them.

        Reported rather than acted on. The value column is stated in riyals -
        it is what the column is headed - so the totals hold whatever the
        invoices were written in; but a register naming three currencies is
        worth an auditor's eye before its total is put beside a return box.
        """
        seen: list[str] = []
        for line in self.declarations:
            stated = (line.invoice_currency or "").strip()
            if stated and stated not in seen:
                seen.append(stated)
        return seen

    @property
    def period(self) -> tuple[date | None, date | None]:
        dates = sorted(line.declaration_date for line in self.declarations if line.declaration_date)
        return (dates[0], dates[-1]) if dates else (None, None)


def _derive_value(line: CustomsDeclaration) -> None:
    """The base the expected VAT was charged on, where the extract states no value.

    The expected VAT at the standard rate in force on the declaration's date:
    arithmetic, and marked as derived wherever it is shown. What it gives is the
    VAT base - the value with duty on it - which is what a return's import boxes
    declare. Left unknown where nothing was due, because a nil tax says nothing
    about a value, and where the declaration states no date to take a rate from.
    """
    if line.customs_value is not None or not line.expected_vat or line.declaration_date is None:
        return
    rate = standard_rate_on(line.declaration_date)
    if not rate:
        return
    line.customs_value = quantise(line.expected_vat / rate)
    line.value_derived = True


def parse_customs_register(
    data: bytes,
    kind: DocumentKind,
    sheet_name: str | None = None,
    *,
    profile: dict[str, int | None] | None = None,
) -> ParsedCustomsRegister:
    """Parses one sheet of customs declarations. Never raises for bad content."""
    if kind not in CUSTOMS_KINDS:
        raise ValueError(f"{kind.value} is not a customs register")
    table = parse_table(data, kind, sheet_name, profile=profile)
    return from_table(table, kind)


def parse_import_register(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int | None] | None = None
) -> ParsedCustomsRegister:
    """Goods brought in."""
    return parse_customs_register(data, DocumentKind.CUSTOMS_IMPORT, sheet_name, profile=profile)


def parse_export_register(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int | None] | None = None
) -> ParsedCustomsRegister:
    """Goods that left."""
    return parse_customs_register(data, DocumentKind.CUSTOMS_EXPORT, sheet_name, profile=profile)


def from_table(table: ParsedTable, kind: DocumentKind) -> ParsedCustomsRegister:
    """A customs register built from an already-parsed table."""
    if not table.ok:
        return ParsedCustomsRegister(
            kind=kind,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            mapping=table.mapping,
            skipped=list(table.skipped),
            second_table_row=table.second_table_row,
            unmapped_columns=table.unmapped_columns,
            error=table.error,
        )

    declarations = [
        CustomsDeclaration(
            row_number=record.row_number,
            declaration_number=record.get("declaration_number"),
            provisional_number=record.get("provisional_number"),
            declaration_date=record.get("declaration_date"),
            hijri_date=record.get("hijri_date"),
            trader_name=record.get("trader_name"),
            trader_vatin=record.get("trader_vatin"),
            origin_country=record.get("origin_country"),
            destination_country=record.get("destination_country"),
            description=record.get("description"),
            hs_code=record.get("hs_code"),
            invoice_quantity=record.get("invoice_quantity"),
            invoice_currency=record.get("invoice_currency"),
            gross_weight=record.get("gross_weight"),
            net_weight=record.get("net_weight"),
            customs_value=record.get("customs_value"),
            customs_duty=record.get("customs_duty"),
            import_vat=record.get("import_vat"),
            expected_vat=record.get("expected_vat"),
            raw=dict(record.raw),
        )
        for record in table.rows
    ]
    bound = {b.field for b in table.mapping.bindings if b.bound}
    if "customs_value" not in bound and "expected_vat" in bound:
        for line in declarations:
            _derive_value(line)

    return ParsedCustomsRegister(
        kind=kind,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        mapping=table.mapping,
        declarations=declarations,
        skipped=list(table.skipped),
        second_table_row=table.second_table_row,
        # A field a customs export does not ordinarily carry is not a gap, the
        # way the registers treat theirs: the VAT due is on the authority's
        # extract and on nothing else.
        missing_fields=[
            b.field
            for b in table.mapping.bindings
            if b.column_index is None and b.field not in {f.name for f in schema_for(kind) if not f.expected}
        ],
        unmapped_columns=table.unmapped_columns,
    )
