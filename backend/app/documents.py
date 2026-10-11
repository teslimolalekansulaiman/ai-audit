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
    """Newest first, without loading the file bytes.

    The case's current documents. One replaced or withdrawn after a round read
    it is kept for that round, and is not offered as current evidence here.
    """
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
        .where(CaseDocument.case_id == case_id, CaseDocument.superseded_by.is_(None))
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
    """Takes a document out of the case's current data, by the one rule there is for it.

    A document a round read is kept for that round and withdrawn rather than
    deleted - deleting it took the round's copy with it, which the round's pin
    refuses - and whatever it fed is rebuilt without it either way. See
    :mod:`app.investigation.superseding`.
    """
    from .investigation.ingestion import rebuild_dataset
    from .investigation.superseding import take_off

    document = await get_document(session, case_id, document_id)
    if document is None or document.superseded_by is not None:
        return False
    taken = await take_off(session, document)
    for kind in sorted(taken.kinds, key=lambda k: k.value):
        await rebuild_dataset(session, case_id, kind)
    await session.flush()
    return True
