"""Remembering a column mapping so the same layout resolves itself next time.

Requiring a confirmation is only defensible if it is asked once. A firm sends
the same export every quarter and a practice sends the same export for every
client on that accounting system, so a mapping settled once should never be
asked about again - while a layout that has actually changed must be asked about
immediately, because a moved column is precisely the thing that silently
corrupts a quarter of analysis.

A hash of the header row separates those two cases exactly. Same headers in the
same order, same hash, mapping applied. Anything different - a renamed column, a
new one inserted, a reordering - misses, and the auditor sees it.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..investigation.models import MappingProfile
from .mapper import Mapping, as_profile, map_headers


async def lookup(session: AsyncSession, fingerprint: str, kind: DocumentKind) -> MappingProfile | None:
    return await session.scalar(
        select(MappingProfile).where(
            MappingProfile.fingerprint == fingerprint, MappingProfile.document_kind == kind
        )
    )


async def map_with_profile(
    session: AsyncSession,
    headers: list[object],
    kind: DocumentKind,
    *,
    header_row: int | None = 0,
) -> tuple[Mapping, MappingProfile | None]:
    """Maps a header row, applying a stored profile for this layout if one exists."""
    from .mapper import fingerprint as compute

    stored = await lookup(session, compute(headers), kind)
    bindings = _valid_bindings(stored, len(headers)) if stored else None
    mapping = map_headers(headers, kind, header_row=header_row, profile=bindings)

    if stored is not None:
        stored.times_used += 1
        stored.last_used_at = datetime.now(UTC)
    return mapping, stored


async def remember(
    session: AsyncSession,
    mapping: Mapping,
    *,
    confirmed_by: str = "Auditor",
    label: str = "",
) -> MappingProfile | None:
    """Stores a settled mapping against its layout.

    Only a mapping with nothing left outstanding is worth keeping: storing a
    half-resolved one would mean the next file inherits the same open questions
    while appearing to have been answered.
    """
    if not mapping.complete:
        return None

    existing = await lookup(session, mapping.fingerprint, mapping.document_kind)
    bindings = as_profile(mapping)
    if existing is not None:
        existing.bindings = bindings
        existing.confirmed_by = confirmed_by or existing.confirmed_by
        if label:
            existing.label = label
        return existing

    profile = MappingProfile(
        fingerprint=mapping.fingerprint,
        document_kind=mapping.document_kind,
        bindings=bindings,
        headers=list(mapping.headers),
        label=label or _describe(mapping),
        confirmed_by=confirmed_by,
        times_used=1,
        last_used_at=datetime.now(UTC),
    )
    session.add(profile)
    await session.flush()
    return profile


def _valid_bindings(profile: MappingProfile, width: int) -> dict[str, int]:
    """The profile's bindings, dropping any that no longer fit the sheet.

    A stored profile matched this exact header row, so a column index outside
    the sheet means the row was truncated on the way in. Dropping the binding
    sends that field back for confirmation rather than reading whatever now sits
    at that position.
    """
    return {
        name: index
        for name, index in (profile.bindings or {}).items()
        if isinstance(index, int) and 0 <= index < width
    }


def _describe(mapping: Mapping) -> str:
    """A readable name for a layout, from its own first few columns."""
    shown = [header for header in mapping.headers if header][:3]
    kind = mapping.document_kind.value.replace("_", " ").lower()
    return f"{kind}: {', '.join(shown)}" if shown else kind
