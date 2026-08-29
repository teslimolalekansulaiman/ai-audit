"""Which text of the law applied.

An audit covers a period. The regulation in force during that period is not
necessarily the one in force now, and a retrieval layer that always returns the
current wording will confidently answer a 2021 case with a 2024 rule. That is
not a ranking problem and no amount of embedding quality fixes it.

So the period is resolved to a set of versions *before* anything is retrieved,
and the resolution is reported. Three outcomes are possible and all three are
distinguishable to the caller:

* one version of a document covers the period - the ordinary case;
* several do, because the law changed inside the period, and the answer may
  differ across it;
* the effective dates were never recorded, so which version applied is not
  known.

The third is the one that matters most. It resolves to "we do not know", never
to "the newest" - picking the newest and saying nothing is how a corpus starts
quietly answering historical questions with current law.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from . import indexing
from .models import RegulatoryDocumentVersion


@dataclass(frozen=True, slots=True)
class Choice:
    """One document's resolution for the period asked about."""

    document_code: str
    document_title: str
    version_id: uuid.UUID
    version: str
    language: str
    status: str
    effective_from: date | None
    effective_to: date | None
    #: Why this version was selected, in a sentence an auditor can argue with.
    basis: str
    #: True where the effective dates do not settle it and this is a fallback.
    uncertain: bool = False

    def as_dict(self) -> dict:
        return {
            "document_code": self.document_code,
            "document_title": self.document_title,
            "version_id": str(self.version_id),
            "version": self.version,
            "language": self.language,
            "status": self.status,
            "effective_from": self.effective_from.isoformat() if self.effective_from else None,
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "basis": self.basis,
            "uncertain": self.uncertain,
        }


@dataclass(slots=True)
class Resolution:
    choices: list[Choice] = field(default_factory=list)
    #: Things the caller must be told rather than have decided for them.
    uncertainties: list[str] = field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None

    @property
    def version_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(choice.version_id for choice in self.choices)

    @property
    def confident(self) -> bool:
        return bool(self.choices) and not any(choice.uncertain for choice in self.choices)

    def as_dict(self) -> dict:
        return {
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "confident": self.confident,
            "uncertainties": self.uncertainties,
            "versions": [choice.as_dict() for choice in self.choices],
        }


def _covers(version: RegulatoryDocumentVersion, start: date | None, end: date | None) -> bool:
    if start is None and end is None:
        return True
    if version.effective_from is not None and end is not None and version.effective_from > end:
        return False
    if version.effective_to is not None and start is not None and version.effective_to < start:
        return False
    return True


def _dated(version: RegulatoryDocumentVersion) -> bool:
    return version.effective_from is not None or version.effective_to is not None


async def resolve(
    session: AsyncSession,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    languages: tuple[str, ...] = (),
    document_codes: tuple[str, ...] = (),
) -> Resolution:
    """The versions that governed the period, with the reasoning kept."""
    versions = await indexing.all_versions(session)
    if languages:
        versions = [v for v in versions if v.language in languages]
    if document_codes:
        versions = [v for v in versions if v.document.code in document_codes]

    resolution = Resolution(period_start=period_start, period_end=period_end)
    if not versions:
        resolution.uncertainties.append(
            "No regulatory documents are loaded, so no version could be resolved."
        )
        return resolution

    grouped: dict[tuple[str, str], list[RegulatoryDocumentVersion]] = {}
    for version in versions:
        grouped.setdefault((version.document.code, version.language), []).append(version)

    for (code, language), candidates in sorted(grouped.items()):
        title = candidates[0].document.title
        covering = [v for v in candidates if _covers(v, period_start, period_end)]
        dated = [v for v in covering if _dated(v)]

        if period_start is None and period_end is None:
            chosen = [v for v in candidates if v.status == "ACTIVE"] or candidates
            basis = (
                "No period was given, so the version currently in force was used."
                if len(chosen) == 1
                else "No period was given; every version currently marked in force was included."
            )
            uncertain = len(chosen) > 1
        elif dated:
            chosen = dated
            if len(chosen) == 1:
                one = chosen[0]
                basis = (
                    f"Effective {one.effective_from or 'unrecorded'} to "
                    f"{one.effective_to or 'the present'}, which covers the period asked about."
                )
                uncertain = False
            else:
                basis = (
                    f"{len(chosen)} versions were in force at different points inside the period, "
                    "so the answer may differ across it. All of them were searched."
                )
                uncertain = True
                resolution.uncertainties.append(
                    f"{code} ({language}): the text changed during the period "
                    f"{period_start}-{period_end}. Versions "
                    f"{', '.join(sorted(v.version for v in chosen))} all applied to part of it, "
                    "and which one governs depends on the date of the transaction."
                )
        elif covering:
            chosen = covering
            basis = (
                "No effective dates are recorded for this document, so whether it governed the "
                "period could not be established. It was searched, and the uncertainty is reported."
            )
            uncertain = True
            resolution.uncertainties.append(
                f"{code} ({language}): no effective dates are recorded, so it cannot be confirmed "
                f"that this text was in force during {period_start}-{period_end}. Record "
                "effective_from and effective_to on the version to remove this."
            )
        else:
            resolution.uncertainties.append(
                f"{code} ({language}): no loaded version was in force during "
                f"{period_start}-{period_end}. Nothing from this document was searched."
            )
            continue

        for version in chosen:
            resolution.choices.append(
                Choice(
                    document_code=code,
                    document_title=title,
                    version_id=version.id,
                    version=version.version,
                    language=version.language,
                    status=version.status,
                    effective_from=version.effective_from,
                    effective_to=version.effective_to,
                    basis=basis,
                    uncertain=uncertain,
                )
            )

    return resolution
