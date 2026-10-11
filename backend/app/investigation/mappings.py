"""Settling a column binding the mapper could not, and remembering the answer.

The spec is unambiguous that column names are never assumed, which leaves one
question it cannot answer by itself: what to do when a header genuinely matches
two canonical fields, or matches none. The answer is to ask - once - and then
never ask about that layout again.

What makes asking once defensible is the header-row hash. A firm sends the same
export every quarter and a practice sends the same export for every client on
that accounting system, so a binding settled in January should resolve April's
file silently. A layout that has actually changed misses the hash and comes
back to be confirmed, which is precisely the moment a column has moved under
you and the moment a silent guess would corrupt a quarter of analysis.

Nothing here is analysed on a guessed column. A required field left unbound is
a Critical field-mapping failure reported before any rule runs, and confirming
"this file does not carry that column" is a legitimate answer that is recorded
as one rather than left open.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..ingest.canonical import schema_for
from ..ingest.mapper import READ_NOTE, FieldBinding, Mapping, Resolution, apply_confirmation
from ..ingest.profiles import remember
from ..models import CaseDocument
from . import schemas as S
from .models import MappingProfile, PackSheet
from .sheet_reading import columns_read


async def pending(session: AsyncSession, case_id: uuid.UUID) -> S.MappingWorkView:
    """Every sheet with a binding an auditor still has to settle.

    Each one carries how many layouts of its kind have been confirmed before,
    because that is what separates the two reasons this screen appears and the
    screen could not previously tell them apart. A file of a shape nobody has
    ever answered for is an ordinary first question. A file whose kind has
    stored layouts that this header row missed is a layout that has *moved* -
    the case the fingerprint exists to catch, and the one where the answer
    wants checking rather than repeating.
    """
    sheets = await _sheets(session, case_id)
    outstanding = []
    read = []
    settled = 0
    known: dict[DocumentKind | None, int] = {}
    for sheet, filename in sheets:
        mapping = Mapping.from_dict(sheet.mapping or {})
        if mapping is None:
            continue
        if mapping.complete:
            settled += 1
            # Settled by a model's reading rather than by the headings or a
            # person: listed apart, with its answers as the choices, so the
            # auditor can keep or change them - and nothing waits on it.
            placed = _read_by_model(sheet, mapping)
            if placed:
                read.append(_out(sheet, filename, mapping, open_fields=placed))
            continue
        kind = _kind(sheet)
        if kind not in known:
            known[kind] = await _layouts_for(session, kind)
        outstanding.append(_out(sheet, filename, mapping, known_layouts=known[kind]))
    return S.MappingWorkView(sheets=outstanding, settled=settled, read=read)


def _read_by_model(sheet: PackSheet, mapping: Mapping) -> list[FieldBinding]:
    """The bindings a model placed on this sheet's layout, as it now stands."""
    kind = _kind(sheet)
    if kind is None:
        return []
    placed = columns_read(sheet.reading, kind, mapping.fingerprint)
    return [
        binding
        for binding in mapping.bindings
        if binding.field in placed
        and (
            binding.resolution is Resolution.READ_BY_MODEL
            or (binding.absent and not binding.bound and binding.note.startswith(READ_NOTE))
        )
    ]


async def _layouts_for(session: AsyncSession, kind: DocumentKind | None) -> int:
    """How many header rows of this kind an auditor has confirmed, ever.

    Not scoped to the case or the taxpayer, because a layout is not theirs: a
    practice sends the same export for every client on the same accounting
    system, and that is the whole reason confirming one is worth remembering.
    """
    if kind is None:
        return 0
    return (
        await session.scalar(
            select(func.count()).select_from(MappingProfile).where(MappingProfile.document_kind == kind)
        )
    ) or 0


async def confirm(
    session: AsyncSession,
    case_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: S.MappingConfirmation,
) -> S.SheetMappingOut | None:
    """Applies the auditor's choices, and stores the layout if nothing is left open.

    Only a mapping with nothing outstanding is remembered. Storing a
    half-resolved one would mean the next file inherits the same open questions
    while appearing to have been answered.
    """
    found = await _sheet(session, case_id, sheet_id)
    if found is None:
        return None
    sheet, filename = found

    mapping = Mapping.from_dict(sheet.mapping or {})
    if mapping is None:
        return None

    settled = apply_confirmation(mapping, dict(payload.choices))
    sheet.mapping = settled.as_dict()
    sheet.mapping_fingerprint = settled.fingerprint

    if settled.complete:
        await remember(session, settled, confirmed_by=payload.confirmed_by or "Auditor")
        await _reread(session, case_id, sheet)

    from .enums import EventType
    from .service import record_event

    # Every rule reads the file through this, so a verdict reached before the
    # mapping was confirmed and one reached after are not the same verdict.
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.MAPPING_CONFIRMED,
        title=f"Column mapping confirmed: {filename}",
        detail={
            "sheet": sheet.sheet_name,
            "columns": len(payload.choices),
            "complete": "yes" if settled.complete else "no",
        },
        actor=payload.confirmed_by or "Auditor",
    )
    await session.flush()
    return _out(sheet, filename, settled)


# --------------------------------------------------------------------- helpers
async def _reread(session: AsyncSession, case_id: uuid.UUID, sheet: PackSheet) -> None:
    """Reads the file again, now that the binding is settled.

    The half that was missing. A required column nobody could bind fails the
    parse outright, so the dataset behind the answer holds nothing; storing the
    auditor's choice and stopping there left them looking at the same Critical
    they had just answered, with no way to discover that answering had worked.

    Only a complete mapping triggers this - one with a required field still open
    would parse to the same failure - and the re-read goes through the profile
    the confirmation just stored, so every sheet sharing the layout is picked up
    rather than only the one that was asked about.
    """
    kind = _kind(sheet)
    if kind is None:
        return
    from .ingestion import rebuild_dataset

    await session.flush()  # the profile has to be visible to the lookup
    await rebuild_dataset(session, case_id, kind)


async def _sheets(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[PackSheet, str]]:
    rows = await session.execute(
        select(PackSheet, CaseDocument.filename)
        .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
        .where(CaseDocument.case_id == case_id, CaseDocument.superseded_by.is_(None))
        .order_by(CaseDocument.filename, PackSheet.sheet_name)
    )
    return [(sheet, filename) for sheet, filename in rows]


async def _sheet(
    session: AsyncSession, case_id: uuid.UUID, sheet_id: uuid.UUID
) -> tuple[PackSheet, str] | None:
    row = (
        await session.execute(
            select(PackSheet, CaseDocument.filename)
            .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
            .where(CaseDocument.case_id == case_id, PackSheet.id == sheet_id)
        )
    ).first()
    return (row[0], row[1]) if row else None


def _binding(binding, purposes: dict[str, str]) -> S.FieldBindingOut:
    """One binding, with the sentence saying what the field is for.

    Read from the schema here rather than carried on the binding, because it is
    copy for a screen: storing it would put presentation text in every mapping
    row the platform has ever confirmed, and it would go stale there.
    """
    return S.FieldBindingOut.model_validate({**binding.as_dict(), "purpose": purposes.get(binding.field, "")})


def _out(
    sheet: PackSheet,
    filename: str,
    mapping: Mapping,
    *,
    known_layouts: int = 0,
    open_fields: list[FieldBinding] | None = None,
) -> S.SheetMappingOut:
    """One sheet's binding, with what is open stated separately from what is not.

    The candidates travel with each open field so the auditor picks a column
    rather than typing one - the mapper already knows which columns are
    plausible, and making a person retype a header is how a typo becomes a
    silently wrong binding.

    Each field also carries what it is *for*. A field name and a row of the
    file's own headings is a puzzle; the same thing with a sentence under it is
    a question, and the difference is whether an auditor can answer it without
    knowing how the engine is put together.
    """
    kind = _kind(sheet)
    purposes = {f.name: f.purpose for f in schema_for(kind) if f.purpose} if kind else {}
    return S.SheetMappingOut(
        sheet_id=sheet.id,
        filename=filename,
        sheet_name=sheet.sheet_name,
        document_kind=kind,
        header_row=mapping.header_row,
        headers=list(mapping.headers),
        fingerprint=mapping.fingerprint,
        complete=mapping.complete,
        failure=mapping.failure(),
        bindings=[_binding(b, purposes) for b in mapping.bindings],
        needs_confirmation=[
            _binding(b, purposes) for b in (open_fields if open_fields is not None else _open(mapping))
        ],
        known_layouts=known_layouts,
    )


def _open(mapping: Mapping) -> list[FieldBinding]:
    """The fields still to be settled, each named once.

    A required field the mapper found two candidates for is both ambiguous and
    unbound, so it appeared in the list twice - asked about twice on the screen,
    under the same identifier, with the second answer overwriting the first.
    """
    seen: set[str] = set()
    fields: list[FieldBinding] = []
    unread_figures = (
        tuple(
            binding
            for binding in mapping.bindings
            if not binding.bound and binding.resolution is not Resolution.NOT_NEEDED
        )
        if mapping.figures_unbound
        else ()
    )
    for binding in (*mapping.ambiguous, *mapping.unresolved_required, *unread_figures):
        if binding.field in seen:
            continue
        seen.add(binding.field)
        fields.append(binding)
    return fields


def _kind(sheet: PackSheet) -> DocumentKind | None:
    for name in ("confirmed_kind", "document_kind", "detected_kind"):
        value = getattr(sheet, name, None)
        if isinstance(value, DocumentKind):
            return value
    return None
