"""The return line by line, what each line needs, and planning before the rounds

A return's box was stored as one figure: lines 1.1, 1.2 and 1.3 - standard
rated, the reduced rate and supplies to government bodies - were added into box
1 and the adjustment column was dropped, so the populations that need different
evidence could not be told apart. Each box now keeps the lines it was read from
and the adjustment they state. The box total is unchanged.

A round keeps the assessment it made of the return: each population, the tax
that turns on it, and where the case stands on the evidence it needs.

And a run made before the case holds anything a check can test line by line is
planning, recorded as round 0 and not one of the two rounds. Evidence the
investigator proposes after weighing the return is told apart from the system's
and the auditor's.

Revision ID: 4d8b2f6a9e13
Revises: 7c3d5e9a1f84
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "4d8b2f6a9e13"
down_revision = "7c3d5e9a1f84"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE round_trigger ADD VALUE IF NOT EXISTS 'PLANNING'")
        op.execute("ALTER TYPE recommendation_origin ADD VALUE IF NOT EXISTS 'INVESTIGATION'")

    op.add_column("vat_return_boxes", sa.Column("adjustment", sa.Numeric(18, 2), nullable=True))
    op.add_column(
        "vat_return_boxes",
        sa.Column("lines", postgresql.JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "investigation_rounds",
        sa.Column("evidence_assessment", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    # The enum values stay: Postgres cannot drop a value from a type, and a
    # value nothing writes any more is harmless.
    op.drop_column("investigation_rounds", "evidence_assessment")
    op.drop_column("vat_return_boxes", "lines")
    op.drop_column("vat_return_boxes", "adjustment")
