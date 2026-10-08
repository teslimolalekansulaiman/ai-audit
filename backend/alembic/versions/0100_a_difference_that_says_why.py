"""A difference that says why.

Two things a round knew about each comparison and did not keep. Which of the
three obstacles held a comparison back - evidence, a mapping, a capability -
was worked out again on every screen, and a comparison held because its answer
turned on value nobody had placed came out as a capability the platform lacks
rather than as the auditor's to settle. And a residual left standing because the
comparison concludes in one direction only was stored as "explained" with
nothing to say what explained it.

Revision ID: 4dc856b0eeb3
Revises: 11f442a140a2
"""

import sqlalchemy as sa

from alembic import op

revision = "4dc856b0eeb3"
down_revision = "11f442a140a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reconciliations", sa.Column("blocker", sa.String(16), nullable=True))
    op.add_column("reconciliations", sa.Column("note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("reconciliations", "note")
    op.drop_column("reconciliations", "blocker")
