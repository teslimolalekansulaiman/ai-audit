"""Excel evidence attached to a case."""

import re
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from .. import documents, services
from ..db import get_session
from ..domain.spreadsheet import MAX_UPLOAD_BYTES, SpreadsheetError
from ..schemas import CaseDocumentOut, DocumentRejection, DocumentUploadResult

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


@router.post("", response_model=DocumentUploadResult, status_code=http_status.HTTP_201_CREATED)
async def upload_case_documents(
    case_id: uuid.UUID,
    files: list[UploadFile] = File(..., description="One or more .xlsx/.xlsm workbooks"),
    session: AsyncSession = Depends(get_session),
) -> DocumentUploadResult:
    """Attaches workbooks, reporting each file's outcome separately.

    A rejected file does not discard the rest of the batch - the auditor keeps
    what was valid and sees exactly what failed and why.
    """
    case = await _require_case(session, case_id)

    accepted: list[CaseDocumentOut] = []
    rejected: list[DocumentRejection] = []

    for upload in files:
        filename = upload.filename or "unnamed"
        try:
            data = await upload.read()
            if len(data) > MAX_UPLOAD_BYTES:
                raise SpreadsheetError(
                    f"'{filename}' exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
                )
            document = await documents.attach_document(
                session, case, filename=filename, content_type=upload.content_type or "", data=data
            )
            accepted.append(CaseDocumentOut.model_validate(document, from_attributes=True))
        except (SpreadsheetError, services.ConflictError) as error:
            rejected.append(DocumentRejection(filename=filename, reason=str(error)))
        finally:
            await upload.close()

    return DocumentUploadResult(accepted=accepted, rejected=rejected)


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
