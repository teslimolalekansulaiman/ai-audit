"""Turning an uploaded document into a versioned, queryable dataset.

Parsing happens once, on upload, so every later round reads the same normalised
rows rather than re-reading a spreadsheet. Each parse produces a new dataset
version; earlier versions stay, because rounds are pinned to the version they
analysed.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind, ValidationStatus
from ..ingest import parse_register, parse_vat_return
from ..ingest.workbook import read_sheet
from ..models import CaseDocument
from .enums import DatasetKind, ParseStatus
from .models import ColumnMapping, Dataset, EvidenceRow, RegisterRow, VatReturnBox

#: Which parsed dataset a document kind produces. Kinds absent from this map are
#: stored as evidence but enable no dataset-specific rules yet.
DOCUMENT_TO_DATASET: dict[DocumentKind, DatasetKind] = {
    DocumentKind.VAT_RETURN: DatasetKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
    DocumentKind.SALES_INVOICE: DatasetKind.SALES_INVOICE,
    DocumentKind.PURCHASE_INVOICE: DatasetKind.PURCHASE_INVOICE,
    DocumentKind.TRIAL_BALANCE: DatasetKind.TRIAL_BALANCE,
    DocumentKind.GENERAL_LEDGER: DatasetKind.GENERAL_LEDGER,
    DocumentKind.BANK_STATEMENT: DatasetKind.BANK_STATEMENT,
    DocumentKind.POS_REPORT: DatasetKind.POS_REPORT,
    DocumentKind.CUSTOMS_IMPORT: DatasetKind.CUSTOMS_IMPORT,
}

#: Header aliases for evidence sheets, which are simpler than the registers.
_EVIDENCE_ALIASES: dict[DatasetKind, dict[str, tuple[str, ...]]] = {
    DatasetKind.SALES_INVOICE: {
        "invoice_number": ("invoice number", "invoice no", "invoice"),
        "tax_treatment": ("tax treatment", "treatment", "vat treatment"),
        "evidence_reference": ("evidence reference", "evidence", "proof", "customs declaration"),
        "amount_excl_vat": ("amount excl vat", "amount", "net amount"),
    },
    DatasetKind.TRIAL_BALANCE: {
        "account_code": ("account code", "code", "account"),
        "account_name": ("account name", "name", "description"),
        "category": ("category", "type", "classification"),
        "debit": ("debit", "dr"),
        "credit": ("credit", "cr"),
    },
}


async def _next_version(session: AsyncSession, case_id: uuid.UUID, kind: DatasetKind) -> int:
    result = await session.execute(
        select(Dataset.version).where(Dataset.case_id == case_id, Dataset.kind == kind)
    )
    versions = [row for row in result.scalars()]
    return (max(versions) + 1) if versions else 1


def _match_evidence_headers(headers: list[object], kind: DatasetKind) -> dict[str, int]:
    from ..ingest.mapping import normalise_header

    aliases = _EVIDENCE_ALIASES.get(kind, {})
    mapping: dict[str, int] = {}
    for index, header in enumerate(headers):
        cleaned = normalise_header(header)
        if not cleaned:
            continue
        for field, options in aliases.items():
            if field in mapping:
                continue
            if any(
                cleaned == normalise_header(option) or normalise_header(option) in cleaned
                for option in options
            ):
                mapping[field] = index
                break
    return mapping


async def ingest_document(session: AsyncSession, document: CaseDocument) -> Dataset:
    """Parses a document and stores it as the current dataset for its kind."""
    dataset_kind = DOCUMENT_TO_DATASET.get(document.document_kind)
    if dataset_kind is None:
        dataset = Dataset(
            case_id=document.case_id,
            document_id=document.id,
            kind=DatasetKind.GENERAL_LEDGER,
            version=1,
            checksum=document.sha256,
            parse_status=ParseStatus.FAILED,
            parse_error=f"{document.document_kind.value} is stored as evidence but has no parser yet.",
            is_current=False,
        )
        session.add(dataset)
        await session.flush()
        return dataset

    version = await _next_version(session, document.case_id, dataset_kind)
    # Only the newest version of a kind feeds a new round.
    await session.execute(
        update(Dataset)
        .where(Dataset.case_id == document.case_id, Dataset.kind == dataset_kind)
        .values(is_current=False)
    )

    dataset = Dataset(
        case_id=document.case_id,
        document_id=document.id,
        kind=dataset_kind,
        version=version,
        checksum=document.sha256,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()

    if dataset_kind is DatasetKind.VAT_RETURN:
        _ingest_vat_return(session, dataset, document.data)
    elif dataset_kind in (DatasetKind.SALES_REGISTER, DatasetKind.PURCHASE_REGISTER):
        _ingest_register(session, dataset, document)
    else:
        _ingest_evidence(session, dataset, document.data, dataset_kind)

    document.validation_status = (
        ValidationStatus.VALIDATED if dataset.parse_status is ParseStatus.PARSED else ValidationStatus.ERROR
    )
    await session.flush()
    return dataset


def _ingest_vat_return(session: AsyncSession, dataset: Dataset, data: bytes) -> None:
    parsed = parse_vat_return(data)
    dataset.sheet_name = parsed.sheet_name
    dataset.period_from, dataset.period_to = parsed.period_from, parsed.period_to
    dataset.row_count = len(parsed.boxes)
    if parsed.error:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = parsed.error
        return
    for key, entry in parsed.boxes.items():
        session.add(
            VatReturnBox(
                dataset_id=dataset.id,
                box_code=entry.box.code,
                box_key=key,
                label=entry.box.label,
                section=entry.box.section.value,
                amount=entry.amount,
                vat=entry.vat,
                raw_label=entry.raw_label,
            )
        )
    dataset.total_amount = parsed.amount("total_sales")
    dataset.total_vat = parsed.vat("standard_rated_sales")


def _ingest_register(session: AsyncSession, dataset: Dataset, document: CaseDocument) -> None:
    parsed = parse_register(document.data, document.document_kind)
    dataset.sheet_name = parsed.sheet_name
    dataset.header_row = parsed.header_row
    dataset.missing_fields = list(parsed.missing_fields)
    dataset.skipped_rows = [{"row": s.row_number, "reason": s.reason} for s in parsed.skipped]
    if parsed.error:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = parsed.error
        return
    if parsed.missing_fields:
        # Usable, but the auditor is asked to confirm the mapping first.
        dataset.parse_status = ParseStatus.NEEDS_MAPPING

    for match in parsed.matches:
        session.add(
            ColumnMapping(
                dataset_id=dataset.id,
                field=match.field,
                source_header=match.source_header,
                column_index=match.column_index,
                confidence=Decimal(str(match.confidence)),
            )
        )
    for row in parsed.rows:
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=row.row_number,
                invoice_number=row.invoice_number,
                invoice_date=row.invoice_date,
                counterparty_tax_id=row.counterparty_tax_id,
                counterparty_name=row.counterparty_name,
                description=row.description,
                amount_excl_vat=row.amount_excl_vat,
                vat_charged=row.vat_charged,
                total_incl_vat=row.total_incl_vat,
                implied_vat_rate=row.implied_vat_rate,
                raw=row.raw,
            )
        )
    dataset.row_count = parsed.invoice_count
    dataset.total_amount = parsed.total_amount
    dataset.total_vat = parsed.total_vat
    dataset.total_gross = parsed.total_gross
    dataset.period_from, dataset.period_to = parsed.period


def _ingest_evidence(session: AsyncSession, dataset: Dataset, data: bytes, kind: DatasetKind) -> None:
    sheet, rows = read_sheet(data)
    dataset.sheet_name = sheet
    if not rows:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = "The sheet is empty."
        return

    header_index, mapping = None, {}
    for index, row in enumerate(rows[:10]):
        candidate = _match_evidence_headers(row, kind)
        if len(candidate) > len(mapping):
            header_index, mapping = index, candidate
    if not mapping:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = "No recognisable columns were found for this evidence type."
        return

    dataset.header_row = header_index
    count = 0
    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        record = {
            field: row[index]
            for field, index in mapping.items()
            if index < len(row) and row[index] is not None
        }
        if not record:
            continue
        session.add(
            EvidenceRow(dataset_id=dataset.id, row_number=offset, data={k: str(v) for k, v in record.items()})
        )
        count += 1
    dataset.row_count = count
