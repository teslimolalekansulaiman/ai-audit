"""The line of the file behind each of a check's exceptions.

A rule records which row it is about and what it measured there. What the row
*is* - whose invoice, which date, for how much, and what the file wrote in a
cell that would not read - lives on the stored line, and is read from there
rather than copied by each of a hundred and forty rules into its own figures.
Copying is how most of them came to copy nothing: the check on undated
invoices recorded a row number, so the screen could say that one line had no
readable date and not which line, whose, for how much, or what its date cell
held.

Nothing here judges anything. A line is shown as the file states it, and a
cell that did not read is shown as written rather than as empty.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..ingest.canonical import cells_by_column
from . import schemas as S
from .enums import DatasetKind
from .ingestion import DOCUMENT_TO_DATASET
from .models import BankLine, CustomsDeclarationLine, Dataset, LedgerAccount, RegisterRow, RuleException

#: Row numbers are offset by this per source sheet when a population is read
#: from several (see :mod:`app.investigation.ingestion`), so the block says
#: which sheet a line came from and the remainder says which row of it.
_ROW_BLOCK = 1_000_000

_DOCUMENT_OF: dict[DatasetKind, DocumentKind] = {
    dataset: kind for kind, dataset in DOCUMENT_TO_DATASET.items()
}

#: Who the other party on a register line is to the taxpayer. A heading an
#: auditor reads, not a fact a check relies on.
_ROLE: dict[DatasetKind, str] = {
    DatasetKind.SALES_REGISTER: "Customer",
    DatasetKind.TAXPAYER_EXPORTS: "Customer",
    DatasetKind.PURCHASE_REGISTER: "Supplier",
    DatasetKind.TAXPAYER_IMPORTS: "Supplier",
    DatasetKind.EXEMPT_PURCHASES: "Supplier",
    DatasetKind.REVERSE_CHARGE_PURCHASES: "Supplier",
}


@dataclass(frozen=True, slots=True)
class _Field:
    key: str
    label: str
    #: The stored column it is read from.
    column: str
    money: bool = False
    #: What the line is named by, read first.
    lead: bool = False


#: What each kind of line states, in the order an auditor reads one: what
#: identifies it, then what it came to. The counterparty's heading on a
#: register is the population's own (supplier or customer), set per line.
_REGISTER = (
    _Field("invoice_number", "Invoice", "invoice_number", lead=True),
    _Field("date", "Date", "invoice_date", lead=True),
    _Field("counterparty", "Counterparty", "counterparty_name", lead=True),
    _Field("tax_number", "Tax number", "counterparty_tax_id"),
    _Field("country", "Country", "counterparty_country"),
    _Field("description", "Description", "description"),
    _Field("currency", "Currency", "invoice_currency"),
    _Field("net", "Net (SAR)", "amount_excl_vat", money=True),
    _Field("vat", "VAT (SAR)", "vat_charged", money=True),
)
_BANK = (
    _Field("date", "Date", "transaction_date", lead=True),
    _Field("description", "Description", "description", lead=True),
    _Field("counterparty", "Counterparty", "counterparty_ref"),
    _Field("in", "In (SAR)", "deposit_amount", money=True),
    _Field("out", "Out (SAR)", "withdrawal_amount", money=True),
    _Field("balance", "Balance (SAR)", "running_balance", money=True),
)
_CUSTOMS = (
    _Field("declaration", "Declaration", "declaration_number", lead=True),
    _Field("provisional", "Provisional number", "provisional_number", lead=True),
    _Field("date", "Date", "declaration_date", lead=True),
    _Field("hijri_date", "Hijri date", "hijri_date"),
    _Field("counterparty", "Trader", "trader_name", lead=True),
    _Field("tax_number", "Tax number", "trader_vatin"),
    _Field("description", "Description", "description"),
    _Field("hs_code", "HS code", "hs_code"),
    _Field("currency", "Currency", "invoice_currency"),
    _Field("value", "Customs value (SAR)", "customs_value", money=True),
    _Field("vat", "Import VAT (SAR)", "import_vat", money=True),
)
_LEDGER = (
    _Field("account", "Account", "gl_account_code", lead=True),
    _Field("account_name", "Name", "account_name", lead=True),
    _Field("opening_debit", "Opening Dr", "opening_debit", money=True),
    _Field("opening_credit", "Opening Cr", "opening_credit", money=True),
    _Field("period_debit", "Period Dr", "period_debit", money=True),
    _Field("period_credit", "Period Cr", "period_credit", money=True),
    _Field("period_net", "Period net", "period_net", money=True),
    _Field("closing_debit", "Closing Dr", "closing_debit", money=True),
    _Field("closing_credit", "Closing Cr", "closing_credit", money=True),
)

#: Each table an exception can point into: the column recording it, the model,
#: and what such a line states.
_KINDS = (
    ("register_row_id", RegisterRow, _REGISTER),
    ("bank_line_id", BankLine, _BANK),
    ("customs_line_id", CustomsDeclarationLine, _CUSTOMS),
    ("ledger_account_id", LedgerAccount, _LEDGER),
)


def _where(dataset: Dataset | None, raw: dict | None, row_number: int) -> tuple[int, str]:
    """The row in its own sheet, and the workbook and sheet it is in.

    The reader writes the source onto each line where it read the population
    from several sheets; otherwise the dataset's own list of sources says it,
    in the order the row numbers were blocked.
    """
    block, row = divmod(row_number, _ROW_BLOCK)
    raw = raw or {}
    filename, sheet = str(raw.get("_source_file") or ""), str(raw.get("_source_sheet") or "")
    if not (filename or sheet) and dataset is not None:
        sources = dataset.sources or []
        if block < len(sources):
            source = sources[block] or {}
            filename, sheet = source.get("filename") or "", source.get("sheet_name") or ""
    return row, " / ".join(part for part in (filename, sheet) if part)


def _shown(value) -> str | None:
    if value is None:
        return None
    text = value.isoformat() if hasattr(value, "isoformat") else str(value)
    return text if text.strip() else None


def line_out(line, dataset: Dataset | None, fields: tuple[_Field, ...]) -> S.ExceptionLineOut:
    """One stored line, as the file states it."""
    kind = dataset.kind if dataset is not None else None
    document = _DOCUMENT_OF.get(kind) if kind is not None else None
    cells = cells_by_column(document, getattr(line, "raw", None))
    row, source = _where(dataset, getattr(line, "raw", None), line.row_number)
    stated = []
    for spec in fields:
        value = _shown(getattr(line, spec.column, None))
        written = cells.get(spec.column) if value is None else None
        label = spec.label
        if spec.key == "counterparty" and fields is _REGISTER:
            label = _ROLE.get(kind, label)
        stated.append(
            S.LineFieldOut(
                key=spec.key, label=label, value=value, written=written, money=spec.money, lead=spec.lead
            )
        )
    return S.ExceptionLineOut(
        document=DOCUMENT_KIND_LABELS.get(document, "") if document is not None else "",
        source=source,
        row_number=row,
        fields=stated,
    )


async def exceptions_out(session: AsyncSession, rows: Sequence[RuleException]) -> list[S.RuleExceptionOut]:
    """A check's exceptions, each with the line it is about where it is about one."""
    found: dict[tuple[str, uuid.UUID], tuple[object, tuple[_Field, ...]]] = {}
    others = {row.id: _others(row) for row in rows}
    for column, model, fields in _KINDS:
        wanted = {getattr(row, column) for row in rows if getattr(row, column) is not None}
        wanted |= {pointer for pointers in others.values() for kind, pointer in pointers if kind == column}
        if not wanted:
            continue
        lines = await session.execute(select(model).where(model.id.in_(wanted)))
        found.update(((column, line.id), (line, fields)) for line in lines.scalars())

    dataset_ids = {line.dataset_id for line, _ in found.values()}
    datasets: dict[uuid.UUID, Dataset] = {}
    if dataset_ids:
        loaded = await session.execute(select(Dataset).where(Dataset.id.in_(dataset_ids)))
        datasets = {dataset.id: dataset for dataset in loaded.scalars()}

    def shown(column: str, pointer: uuid.UUID) -> S.ExceptionLineOut | None:
        if (column, pointer) not in found:
            return None
        stored, fields = found[(column, pointer)]
        return line_out(stored, datasets.get(stored.dataset_id), fields)

    out = []
    for row in rows:
        line = None
        for column, _model, _fields in _KINDS:
            pointer = getattr(row, column)
            if pointer is not None and (line := shown(column, pointer)) is not None:
                break
        out.append(
            S.RuleExceptionOut(
                reference=row.reference,
                computed=dict(row.computed or {}),
                amount=row.amount,
                vat_impact=row.vat_impact,
                line=line,
                with_lines=[
                    other
                    for column, pointer in others[row.id]
                    if (other := shown(column, pointer)) is not None
                ],
            )
        )
    return out


def _others(row: RuleException) -> list[tuple[str, uuid.UUID]]:
    """The other lines an exception is about, as (column, id), in the order recorded.

    Read defensively: the list is stored JSON, and an entry naming a column no
    line kind uses, or an id that does not parse, is skipped rather than
    trusted - a line that cannot be found is not shown, never guessed at.
    """
    known = {column for column, _model, _fields in _KINDS}
    pointers = []
    for entry in getattr(row, "with_lines", None) or []:
        if not isinstance(entry, dict) or entry.get("column") not in known:
            continue
        try:
            pointers.append((entry["column"], uuid.UUID(str(entry.get("id")))))
        except ValueError:
            continue
    return pointers
