"""A step that cannot run until somebody has settled what it reads.

The rule store kept a workflow and ran the one kind of step that executes. What
it could not do was sequence them: a rule whose measure reads the roles an
auditor confirmed had no way to say so, and a measure over accounts nobody has
classified does not fail - it reads zero accounts and reports a clean zero,
which is the false pass this engine exists to refuse.

So a step declares the reading question its input comes from, and the case
carries it. Before the measure runs, the round asks whether that question is
settled on this case; where it is not, the probe does not run and says which
decision is holding it. When the auditor settles it, the next round runs it -
which is also how a rule resumes without anybody re-publishing anything.

One column, on the case rather than on the rule, because the case is where a
question is settled and where the gate is therefore enforced.

Revision ID: f8d41b6e2c07
Revises: e3c9f17a4d82
"""

import sqlalchemy as sa
from alembic import op

revision = "f8d41b6e2c07"
down_revision = "e3c9f17a4d82"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "case_probes",
        sa.Column("waits_for", sa.String(64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("case_probes", "waits_for")
