"""Evidence attached to a case: reading it back, and taking it off.

Attaching happens in :mod:`app.investigation.ingestion`, which classifies every
worksheet of every workbook as it arrives. There was a second, older route here
that stored a file without looking inside it at all; it is gone, because a file
whose contents nobody read is a file nobody can say is in the right place.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CaseDocument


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
