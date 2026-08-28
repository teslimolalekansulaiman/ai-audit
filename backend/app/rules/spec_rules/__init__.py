"""The spec's rules, implemented.

Importing this package registers every implementation against its rule id. The
modules are imported here rather than by whoever happens to call the engine,
because a rule that is never imported is never registered, and an unregistered
rule reports NOT_RUN - so a forgotten import would take a working check off the
validation screen without failing anything. :func:`app.rules.rulebook.coverage`
compares the two sets and a test fails the build when they disagree, which only
works if the modules are loaded by the time it looks.

Grouped by what they read rather than by rule id prefix:

``data``
    Completeness, format, range and per-invoice arithmetic on one register.
``vat_math``
    Output and input VAT rate arithmetic, line by line.
``integrity``
    Sequence, duplicates and cut-off across a register's population.
``reconciliation``
    The return against the registers it should have been drawn from.
``ledger``
    The registers against the general ledger that recorded the money.
``bank``
    The bank statement against the sales it should reflect, and the ledger.
``credit_notes``
    Credit notes against the invoices they reduce and the period they land in.
"""

from . import (  # noqa: F401 - imported for the registration side effect
    bank,
    credit_notes,
    data,
    integrity,
    ledger,
    reconciliation,
    vat_math,
)

__all__ = [
    "bank",
    "credit_notes",
    "data",
    "integrity",
    "ledger",
    "reconciliation",
    "vat_math",
]
