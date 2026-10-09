"""Excel evidence attached to a case."""

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import documents, services
from ..db import get_session
from ..domain.documents import DocumentKind
from ..domain.money import money
from ..domain.spreadsheet import SpreadsheetError
from ..ingest.canonical import TABULAR_KINDS
from ..ingest.returns import parse_vat_return
from ..ingest.workbook import read_sheet, sheet_names
from ..investigation.ingestion import _parse_with_profile
from ..investigation.models import PackSheet
from ..schemas import (
    CaseDocumentOut,
    DocumentPreview,
    SheetPreview,
)

router = APIRouter(prefix="/cases/{case_id}/documents", tags=["documents"])


def _safe_filename(name: str) -> str:
    """Strips anything that could break out of the Content-Disposition header."""
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name) or "document.xlsx"


async def _require_case(session: AsyncSession, case_id: uuid.UUID):
    case = await services.get_case(session, case_id)
    if case is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Audit case not found.")
    return case


@router.get("", response_model=list[CaseDocumentOut])
async def list_case_documents(
    case_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> list[CaseDocumentOut]:
    await _require_case(session, case_id)
    return [
        CaseDocumentOut.model_validate(row, from_attributes=True)
        for row in await documents.list_documents(session, case_id)
    ]


#: Rows returned to the viewer. A return is one screen; a register can be tens
#: of thousands of lines, and the viewer is for looking at what was uploaded,
#: not for reading a register end to end.
_PREVIEW_ROWS = 400

#: Kinds read as an invoice table, whose columns are mapped rather than named
#: by a form.
#:
#: Taken from the mapper's own list rather than named again. A third copy of it
#: here is what left the taxpayer's listings without a "how this sheet was
#: read" panel at all: no column roles, so the block is hidden, and the warning
#: about columns nothing was read from never renders. On a file carrying every
#: money column twice - once in the invoice currency and once in riyals - that
#: panel is the only place a person can see which of the two was taken, and the
#: difference between them is the exchange rate.
_REGISTER_KINDS = tuple(
    kind
    for kind in TABULAR_KINDS
    if kind not in (DocumentKind.BANK_STATEMENT, DocumentKind.TRIAL_BALANCE)
    and kind not in (DocumentKind.CUSTOMS_IMPORT, DocumentKind.CUSTOMS_EXPORT)
)


def _cell_text(value: object) -> str:
    """One cell as it should be read, not as Python repr would write it."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _sheet_headers(rows: list[list[object]], columns) -> dict[str, str]:
    """What the sheet calls the columns it named, keyed by column index.

    A return heads its figure columns - "Applied Amount", "VAT amount" - and
    those are the words the auditor reads in Excel. The label and numbering
    columns usually carry no heading at all, and are left to the role name.
    """
    wanted = [column for column in columns if column is not None]
    if not wanted:
        return {}
    for row in rows[:12]:
        if any(money(cell) is not None for cell in row):
            continue  # A figure row, so not the heading.
        found = {
            str(column): _cell_text(row[column])
            for column in wanted
            if column < len(row) and _cell_text(row[column])
        }
        if len(found) >= 2:
            return found
    return {}


@router.get("/{document_id}/preview", response_model=DocumentPreview)
async def preview_case_document(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    sheet: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> DocumentPreview:
    """The uploaded workbook as a grid, with how the parser read it.

    Served rather than rendered in the browser because the server already has
    the reader: the same ``read_sheet`` the ingest uses produces the grid, so
    what the auditor sees is what the platform saw, down to the blank spacer
    columns that decide which figure is the VAT.
    """
    document = await documents.get_document(session, case_id, document_id)
    if document is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found.")

    try:
        names = sheet_names(document.data)
        sheet_title, rows = read_sheet(document.data, sheet)
    except SpreadsheetError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error

    preview = SheetPreview(
        sheet_name=sheet_title,
        rows=[[_cell_text(cell) for cell in row] for row in rows[:_PREVIEW_ROWS]],
        truncated=len(rows) > _PREVIEW_ROWS,
        total_rows=len(rows),
    )

    # How this sheet was read, in whatever terms its kind is read by: a return
    # has five roles the form gives it, a register has the fields its columns
    # were mapped to. Both answer the same question - which column was taken
    # for what - and that is the one an auditor cannot check from the figures.
    roles: dict[str, int] = {}
    recognised = 0
    unmatched: list[str] = []
    parsed_rows = 0
    unread: list[str] = []
    #: The sheet's own word for a column, where the sheet gives one.
    labels: dict[str, str] = {}

    if document.document_kind == DocumentKind.VAT_RETURN:
        parsed = parse_vat_return(document.data, sheet_title)
        roles = {"label": parsed.label_column, **parsed.header_columns}
        if parsed.number_column is not None:
            roles["number"] = parsed.number_column
        recognised = len(parsed.boxes)
        unmatched = parsed.unmatched_rows
        labels = _sheet_headers(rows, parsed.header_columns.values())
    elif document.document_kind in _REGISTER_KINDS:
        # Read the way the dataset read it: through a layout an auditor settled
        # for these headings, and what a model placed where they could not. On
        # the headings alone, a register whose card says three invoices showed
        # none read here, because its tax column is one only those answered.
        filed = await session.scalar(
            select(PackSheet).where(PackSheet.document_id == document.id, PackSheet.sheet_name == sheet_title)
        )
        register = await _parse_with_profile(
            session,
            document.data,
            document.document_kind,
            sheet_title,
            reading=filed.reading if filed is not None else None,
            count=False,
        )
        roles = {match.field: match.column_index for match in register.matches}
        parsed_rows = len(register.rows)
        mapped = {match.column_index for match in register.matches}
        header_row = register.header_row or 0
        headers = rows[header_row] if header_row < len(rows) else []
        unread = [
            _cell_text(cell)
            for column, cell in enumerate(headers)
            if column not in mapped and _cell_text(cell)
        ]
        # The register names its own columns, and those names are what the
        # auditor reads in Excel. Ours are for the engine.
        labels = {
            str(match.column_index): match.source_header for match in register.matches if match.source_header
        }

    return DocumentPreview(
        id=document.id,
        filename=document.filename,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        document_kind=document.document_kind,
        sheet_names=names,
        sheet=preview,
        column_roles=roles,
        column_labels=labels,
        recognised_boxes=recognised,
        unmatched_rows=unmatched,
        parsed_rows=parsed_rows,
        unread_columns=unread,
    )


@router.get("/{document_id}/download")
async def download_case_document(
    case_id: uuid.UUID, document_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> Response:
    document = await documents.get_document(session, case_id, document_id)
    if document is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return Response(
        content=document.data,
        media_type=document.content_type,
        headers={"Content-Disposition": f'attachment; filename="{_safe_filename(document.filename)}"'},
    )


@router.delete("/{document_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_case_document(
    case_id: uuid.UUID, document_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> Response:
    if not await documents.delete_document(session, case_id, document_id):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
