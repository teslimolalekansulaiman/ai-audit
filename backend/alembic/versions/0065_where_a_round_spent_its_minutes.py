"""Where a round spent its minutes, recorded on the round

A round runs eight phases one after another, and nothing measured any of them.
The screen announced each one by name as it started and the clock was never
read, so the moment a round finished the only fact left about its duration was
how long the whole thing took.

That gap was not harmless. Every account of where a round spends its time was
reconstructed from the latencies of the model calls it makes - which is the
only per-phase data that existed - and the phase running the deterministic
rules makes no model calls at all. It was absent from the reconstruction
entirely, and nothing measured the whole to catch the omission. A round
projected at five and a half minutes took eight.

So the durations are stored beside the round they describe. On the round rather
than in a log because the question is asked later and about a particular one:
this case against that one, round 2 against round 1, a full register against a
sample. A log answers that for whoever still has the log; a column answers it
in a query, for every round ever run.

Empty for every round that ran before this, and that is the correct value
rather than a backfill. Empty means the phases were not measured. It does not
mean they were instant, and nothing may average over it as though it were zero.

Revision ID: d58e3b04f71c
Revises: b41d7e29c8a5
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d58e3b04f71c"
down_revision = "b41d7e29c8a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "investigation_rounds",
        sa.Column(
            "phase_seconds",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("investigation_rounds", "phase_seconds")
