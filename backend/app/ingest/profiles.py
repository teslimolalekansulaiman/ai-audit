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

from collections import Counter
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


def _valid_bindings(profile: MappingProfile, width: int) -> dict[str, int | None]:
    """The profile's bindings, dropping any that no longer fit the sheet.

    A stored profile matched this exact header row, so a column index outside
    the sheet means the row was truncated on the way in. Dropping the binding
    sends that field back for confirmation rather than reading whatever now sits
    at that position.

    So does a column the profile gives to more than one field. A confirmation
    used to accept that - one figure read as an opening and a closing balance -
    and a profile stored from it is a contradiction, not a layout: applied, it
    would read the figure twice on every later file with the same headings.
    Those fields go back to the mapper, and to the auditor if it cannot settle
    them; the rest of the profile still applies.

    A field stored against no column is the auditor's "not in this file", and
    is kept: it is an answer about these headings like any other.
    """
    stored = profile.bindings or {}
    fitting = {name: index for name, index in stored.items() if isinstance(index, int) and 0 <= index < width}
    uses = Counter(fitting.values())
    kept: dict[str, int | None] = {name: None for name, index in stored.items() if index is None}
    kept.update({name: index for name, index in fitting.items() if uses[index] == 1})
    return kept


def _describe(mapping: Mapping) -> str:
    """A readable name for a layout, from its own first few columns."""
    shown = [header for header in mapping.headers if header][:3]
    kind = mapping.document_kind.value.replace("_", " ").lower()
    return f"{kind}: {', '.join(shown)}" if shown else kind
