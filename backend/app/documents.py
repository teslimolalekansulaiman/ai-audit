"""Evidence attached to a case.

Auditors attach the taxpayer's Excel workbooks here. Each upload is validated as
a real workbook before it enters the evidence trail.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .domain.documents import DocumentPack
from .domain.spreadsheet import checksum, inspect_workbook
from .models import AuditCase, CaseDocument
from .services import ConflictError


async def attach_document(
    session: AsyncSession, case: AuditCase, *, filename: str, content_type: str, data: bytes
) -> CaseDocument:
    """Validates and stores one workbook. Raises on a non-workbook or a duplicate."""
    info = inspect_workbook(filename, data)
    digest = checksum(data)

    # Scoped the way the index is: among documents that are still live, and
    # only against ones facing the same way. A blank schedule that went out to
    # the taxpayer and the same workbook coming back are one file by checksum
    # and two different facts.
    existing = await session.scalar(
        select(CaseDocument).where(
            CaseDocument.case_id == case.id,
            CaseDocument.sha256 == digest,
            CaseDocument.superseded_by.is_(None),
            CaseDocument.pack != DocumentPack.OUTBOUND,
        )
    )
    if existing is not None:
        raise ConflictError(
            f"'{existing.filename}' has already been attached to this case (identical contents)."
        )

    document = CaseDocument(
        case_id=case.id,
        filename=filename,
        content_type=content_type or "application/octet-stream",
        size_bytes=len(data),
        sha256=digest,
        sheet_names=list(info.sheet_names),
        total_rows=info.total_rows,
        data=data,
    )
    session.add(document)
    await session.flush()
    return document


async def list_documents(session: AsyncSession, case_id: uuid.UUID) -> list[CaseDocument]:
    """Newest first, without loading the file bytes."""
    result = await session.execute(
        select(
            CaseDocument.id,
            CaseDocument.case_id,
            CaseDocument.filename,
            CaseDocument.content_type,
            CaseDocument.size_bytes,
            CaseDocument.sha256,
            CaseDocument.sheet_names,
            CaseDocument.total_rows,
            CaseDocument.uploaded_at,
        )
        .where(CaseDocument.case_id == case_id)
        .order_by(CaseDocument.uploaded_at.desc())
    )
    return list(result.all())


async def get_document(
    session: AsyncSession, case_id: uuid.UUID, document_id: uuid.UUID
) -> CaseDocument | None:
    """Loads one document including its bytes, for download."""
    return await session.scalar(
        select(CaseDocument).where(CaseDocument.id == document_id, CaseDocument.case_id == case_id)
    )


async def delete_document(session: AsyncSession, case_id: uuid.UUID, document_id: uuid.UUID) -> bool:
    document = await get_document(session, case_id, document_id)
    if document is None:
        return False
    await session.delete(document)
    await session.flush()
    return True
