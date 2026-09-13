"""the bank statement, trial balance and customs registers get checks of their own

Four documents an auditor can attach today were parsed, totalled, shown on the
pack - and read by almost nothing. The bank statement had no check of its own at
all; the trial balance had two, and both of them only in company with the VAT
return; the customs registers had four apiece. Everything else the engine knew
how to say was about the two registers.

Two things this migration carries, both of them plumbing for the checks
themselves:

``rule_category`` gains BANK and LEDGER, so their results have a heading of
their own on the validation screen rather than appearing under a document they
are not about.

``datasets`` gains the two balances a statement states. The parser has read
them since statements were first held as data and the ingestion dropped them on
the floor, which left the one question worth asking of a bank file - does it
walk from one end of the period to the other - unanswerable from anything
stored. Nullable, and usually null: a great many exports carry the movements and
neither end, and that is a limitation of the file rather than a fault.

Revision ID: d7a5c2f1e934
Revises: c4e19b830fd7
Create Date: 2026-09-13 11:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a5c2f1e934"
down_revision: str | None = "c4e19b830fd7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CATEGORIES = ("BANK", "LEDGER")


def upgrade() -> None:
    for value in _CATEGORIES:
        op.execute(f"ALTER TYPE rule_category ADD VALUE IF NOT EXISTS '{value}'")
    op.add_column("datasets", sa.Column("opening_balance", sa.Numeric(18, 2), nullable=True))
    op.add_column("datasets", sa.Column("closing_balance", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    """The columns go; the enum values stay.

    Postgres cannot drop a value from an enum in place, and rebuilding the type
    would mean rewriting every rule result that used one of these to a category
    that no longer exists - which is to say, deleting the verdicts. Nothing
    writes them once the application is rolled back.
    """
    op.drop_column("datasets", "closing_balance")
    op.drop_column("datasets", "opening_balance")
