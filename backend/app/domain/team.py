"""Audit staff roster used to populate the team selectors and auto-assignment.

A real deployment would read this from an HR or identity system; keeping it in
one module means only this file changes when it does.
"""

import random

AUDIT_MANAGERS: tuple[str, ...] = (
    "Abdulrahman Al-Otaibi",
    "Faisal Al-Harbi",
    "Noura Al-Qahtani",
    "Sultan Al-Dossari",
    "Maha Al-Shehri",
)

AUDIT_SUPERVISORS: tuple[str, ...] = (
    "Khalid Al-Mutairi",
    "Reem Al-Ghamdi",
    "Bandar Al-Zahrani",
    "Hessa Al-Subaie",
    "Yousef Al-Anazi",
)

AUDIT_OFFICERS: tuple[str, ...] = (
    "Mohammed Al-Balawi",
    "Sara Al-Juhani",
    "Turki Al-Malki",
    "Lama Al-Rashidi",
    "Omar Al-Sudairi",
    "Jawaher Al-Amri",
)


def auto_assign() -> dict[str, str]:
    """Suggests one name per role.

    Selection is random for now; the seam is here for a workload- or
    sector-aware assignment policy later.
    """
    return {
        "manager": random.choice(AUDIT_MANAGERS),
        "supervisor": random.choice(AUDIT_SUPERVISORS),
        "officer": random.choice(AUDIT_OFFICERS),
    }
