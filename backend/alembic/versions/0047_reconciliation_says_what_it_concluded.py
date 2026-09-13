"""a reconciliation says what it concluded, not only what the two numbers were

Five bridges existed, all of them the VAT return against a register it should
have been compiled from, and each stored two figures and a residual. That is
enough to say "these differ by SAR 4m" and not enough to say anything an auditor
can act on, because the same residual means opposite things depending on whether
the two sides measure the same supplies at all.

So a reconciliation now carries a status. Matched and explained are answers.
Unexplained is a question - it opens an investigation and never a finding.
NOT_COMPARABLE is the one that was missing and matters most: a screen reporting
millions unexplained when the truth is that zero-rated sales and customs exports
are different populations has not found anything, it has invented something, and
an auditor who acts on it loses a round.

``blocked_by`` says what is in the way when nothing ran, because the three kinds
of obstacle need three different actions: a document the taxpayer has, a mapping
the auditor has not settled, or an analysis this platform cannot perform. The
last must never become a letter to the taxpayer.

Seventeen kinds join the five. They come from the reconciliation catalogue - the
books against the registers, goods across the border against both, the money as
the bank recorded it, and the populations a register singles out itself.

Revision ID: f2c8a6d13b57
Revises: e8b3f1d47a29
Create Date: 2026-09-13 18:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f2c8a6d13b57"
down_revision: str | None = "e8b3f1d47a29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Mirrors ``app.investigation.enums.ReconciliationKind`` beyond the original
#: five. The suite fails if the two drift.
_KINDS = (
    "BOOKS_REVENUE",
    "BOOKS_OUTPUT_VAT",
    "BOOKS_INPUT_VAT",
    "BOOKS_NET_VAT",
    "BOOKS_FIXED_ASSETS",
    "BOOKS_INVENTORY",
    "BOOKS_OTHER_INCOME",
    "EXPORTS_VS_RETURN",
    "EXPORTS_VS_SALES",
    "IMPORT_VAT_VS_RETURN",
    "IMPORTS_VS_PURCHASES",
    "BANK_RECEIPTS_VS_SALES",
    "BANK_PAYMENTS_VS_PURCHASES",
    "REVERSE_CHARGE_VS_RETURN",
    "RESTRICTED_INPUT_VS_RETURN",
    "OUT_OF_PERIOD_PURCHASES",
    "CREDIT_NOTES_VS_SALES",
)

_STATUSES = ("MATCHED", "EXPLAINED", "UNEXPLAINED", "NOT_COMPARABLE", "NOT_RUN")

#: ReconciliationSide is not here on purpose. It groups the screen and is never
#: stored - a side is derived from the kind, so an old round groups itself the
#: same way a new one does and there is no column to migrate.


def upgrade() -> None:
    for value in _KINDS:
        op.execute(f"ALTER TYPE reconciliation_kind ADD VALUE IF NOT EXISTS '{value}'")
    postgresql.ENUM(*_STATUSES, name="reconciliation_status").create(
        op.get_bind(), checkfirst=True
    )
    status = postgresql.ENUM(*_STATUSES, name="reconciliation_status", create_type=False)

    # Existing rows predate the vocabulary. They are left at NOT_RUN rather than
    # back-filled from their figures: a status inferred now is not the status
    # the round reached, and a round's conclusions are its own.
    op.add_column(
        "reconciliations",
        sa.Column("status", status, nullable=False, server_default="NOT_RUN"),
    )
    op.add_column("reconciliations", sa.Column("blocked_by", sa.Text(), nullable=True))


def downgrade() -> None:
    """The columns go; the enum values stay.

    Postgres cannot drop a value from an enum in place, and rebuilding the type
    would mean rewriting every reconciliation that used one of the new kinds to
    a kind that no longer exists.
    """
    op.drop_column("reconciliations", "blocked_by")
    op.drop_column("reconciliations", "status")
    postgresql.ENUM(name="reconciliation_status").drop(op.get_bind(), checkfirst=True)
