"""The observation sat on one screen and the Critical it explained on another.

A register whose amounts are all negative is either a sign convention or a
quarter of reversals. The platform identifies that before any rule runs and
says so in a sentence - and then deliberately withholds nothing, because
deciding which of the two it is would be inventing an accounting convention.

What was missing was the other half. Nothing carried the sentence to the
findings it explains, so on a real case the observation said every amount on
this register has an unexamined sign while two Criticals and two Highs
elsewhere claimed SAR 1,143,391.32 and SAR 171,508.68 of over-declared tax that
were nothing but that sign. An auditor who works that out reads past it; the
ones who do not learn to scroll past Criticals, which costs the real ones.

So a finding now carries what a limitation says about it, and it is stored
beside the finding rather than computed for one request - a caveat that lives
only in the response that produced it is one nobody sees on the screen after.

Revision ID: c1a7f43e9d28
Revises: 9b4f2ac71e35
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c1a7f43e9d28"
down_revision = "9b4f2ac71e35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rule_results",
        sa.Column(
            "qualified_by",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("rule_results", "qualified_by")
