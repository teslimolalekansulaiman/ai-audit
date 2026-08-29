"""Audit staff roster, and the caseload each officer is allowed.

A real deployment would read this from an HR or identity system; keeping it in
one module means only this file changes when it does.

The rule that matters here is segregation of caseload. An officer works small
and medium taxpayers, or large ones, and never a mixture. Large-taxpayer audits
are a different discipline - different materiality, different scrutiny, and a
different set of people qualified to run them - so an officer holding one of
each is not a busy officer but a misassignment. It is enforced at the point a
case is assigned rather than checked on a screen afterwards, because a case
already opened against the wrong officer is a case somebody has to unpick.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import StrEnum

from .status import TaxpayerSize


class Caseload(StrEnum):
    """The taxpayer sizes one officer may hold."""

    SMALL_MEDIUM = "SMALL_MEDIUM"
    LARGE = "LARGE"

    @property
    def sizes(self) -> frozenset[TaxpayerSize]:
        if self is Caseload.LARGE:
            return frozenset({TaxpayerSize.LARGE})
        return frozenset({TaxpayerSize.SMALL, TaxpayerSize.MEDIUM})

    def admits(self, size: TaxpayerSize) -> bool:
        return size in self.sizes


CASELOAD_LABELS: dict[Caseload, str] = {
    Caseload.SMALL_MEDIUM: "Small and medium taxpayers",
    Caseload.LARGE: "Large taxpayers",
}


@dataclass(frozen=True, slots=True)
class Auditor:
    """One member of audit staff, as the roster knows them."""

    name: str
    title: str
    #: Which taxpayers this person may be assigned. Managers and supervisors
    #: oversee both segments, so they carry none - the constraint is about who
    #: works a case, not who signs it off.
    caseload: Caseload | None = None


AUDIT_MANAGERS: tuple[Auditor, ...] = (
    Auditor("Abdulrahman Al-Otaibi", "Audit Manager"),
    Auditor("Faisal Al-Harbi", "Audit Manager"),
    Auditor("Noura Al-Qahtani", "Audit Manager"),
    Auditor("Sultan Al-Dossari", "Audit Manager"),
    Auditor("Maha Al-Shehri", "Audit Manager"),
)

AUDIT_SUPERVISORS: tuple[Auditor, ...] = (
    Auditor("Khalid Al-Mutairi", "Audit Supervisor"),
    Auditor("Reem Al-Ghamdi", "Audit Supervisor"),
    Auditor("Bandar Al-Zahrani", "Audit Supervisor"),
    Auditor("Hessa Al-Subaie", "Audit Supervisor"),
    Auditor("Yousef Al-Anazi", "Audit Supervisor"),
)

AUDIT_OFFICERS: tuple[Auditor, ...] = (
    Auditor("Mohammed Al-Balawi", "Audit Officer", Caseload.SMALL_MEDIUM),
    Auditor("Turki Al-Malki", "Audit Officer", Caseload.SMALL_MEDIUM),
    Auditor("Omar Al-Sudairi", "Audit Officer", Caseload.SMALL_MEDIUM),
    Auditor("Sara Al-Juhani", "Senior Audit Officer", Caseload.LARGE),
    Auditor("Lama Al-Rashidi", "Senior Audit Officer", Caseload.LARGE),
    Auditor("Jawaher Al-Amri", "Senior Audit Officer", Caseload.LARGE),
)

_BY_NAME: dict[str, Auditor] = {
    person.name: person for person in AUDIT_MANAGERS + AUDIT_SUPERVISORS + AUDIT_OFFICERS
}


def find(name: str) -> Auditor | None:
    """The roster entry for a name, or None for somebody it does not know."""
    return _BY_NAME.get(name.strip())


def officers_for(size: TaxpayerSize) -> tuple[Auditor, ...]:
    """The officers who may take a taxpayer of this size."""
    return tuple(
        officer
        for officer in AUDIT_OFFICERS
        if officer.caseload is not None and officer.caseload.admits(size)
    )


def may_audit(officer_name: str, size: TaxpayerSize) -> bool:
    """Whether this officer may be assigned a taxpayer of this size.

    An officer the roster does not know is permitted: the roster is a
    convenience for this deployment, not an identity system, and refusing a
    name it has not heard of would make the roster the authority on who exists.
    Once real identities arrive this becomes a lookup that cannot miss.
    """
    officer = find(officer_name)
    if officer is None or officer.caseload is None:
        return True
    return officer.caseload.admits(size)


def auto_assign(size: TaxpayerSize | None = None) -> dict[str, str]:
    """Suggests one name per role, respecting the caseload segregation.

    The size is optional so an early draft with no taxpayer classified yet still
    gets a suggestion; where it is given, the officer offered is always one who
    may take that taxpayer.
    """
    officers = officers_for(size) if size is not None else AUDIT_OFFICERS
    return {
        "manager": random.choice(AUDIT_MANAGERS).name,
        "supervisor": random.choice(AUDIT_SUPERVISORS).name,
        "officer": random.choice(officers or AUDIT_OFFICERS).name,
    }
