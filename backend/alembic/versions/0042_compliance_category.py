"""a category for a check the document evidences rather than is the subject of

The VAT return is ZATCA's own record of what was filed. Six rules that
re-derived its boxes from each other have been removed - they asked whether the
authority's figure agreed with itself, and raised the answer against the
taxpayer.

One rule that reads the return stayed, and it is not a return check: box 14
carrying more than the permitted correction asks whether the taxpayer should
have filed an amended return. Leaving it under VAT_RETURN would keep a "VAT
return validation" group on the screen, which is the heading that made the whole
thing read as an audit of the authority's figures.

The existing value is left in the type. Rounds already run carry results
categorised VAT_RETURN, and removing it would mean rewriting their history to
match a decision taken afterwards.

Revision ID: f1c39a7e5b64
Revises: e5a71c93bd82
Create Date: 2026-09-06 11:15:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f1c39a7e5b64"
down_revision: str | None = "e5a71c93bd82"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE rule_category ADD VALUE IF NOT EXISTS 'COMPLIANCE'")


def downgrade() -> None:
    # Removing a value from a Postgres enum means rebuilding the type and every
    # column using it, and a downgrade that rewrites two result tables to retract
    # a label is a worse risk than the label remaining.
    pass
