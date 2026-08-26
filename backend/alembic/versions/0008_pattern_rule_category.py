"""a rule category for pattern review

Revision ID: 4a7f2c81e6d5
Revises: e91c5a3d7b48
Create Date: 2026-08-26 02:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4a7f2c81e6d5"
down_revision: str | None = "e91c5a3d7b48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Pattern checks ask whether the population behaves the way genuine trading
    # behaves, which is a different question from whether each line is correct,
    # so they are their own category rather than more analytical review.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE rule_category ADD VALUE IF NOT EXISTS 'PATTERN'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum in use, and rewriting the type
    # would rewrite every rule result. The value is additive and inert once the
    # code that writes it is rolled back.
    pass
