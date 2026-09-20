"""The reason a model stopped, and whether it wrote anything

Every adapter already reported ``finish_reason`` into ``CompletionResult`` and
nothing read it. So when an agent that asks for JSON got something else, four
different faults arrived at the auditor as one sentence - the model answered in
prose, the model answered with an array, the answer was truncated, or the whole
budget went on reasoning and nothing was written at all - and the first two are
fixed by changing the configuration while the last two are fixed by raising the
budget. Opposite directions, one message, no way to tell.

Both columns are metadata about the call and not the call's content: a reason
string the provider chose from a fixed set, and a count of characters. No model
output is stored here, which is the same guarantee the table already makes about
prompts and taxpayer figures.

Nullable, and left null for rows written before this: a trace recorded when
nothing captured the reason has no reason, and inventing "stop" for it would
make every historical failure look like a model that chose to answer that way.

Revision ID: c7f3a891d4e6
Revises: 8c5f2a06d1e7
"""

import sqlalchemy as sa
from alembic import op

revision = "c7f3a891d4e6"
down_revision = "8c5f2a06d1e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_traces", sa.Column("finish_reason", sa.String(32), nullable=True))
    op.add_column("llm_traces", sa.Column("response_chars", sa.Integer(), nullable=True))
    # Indexed because the question asked of this table is "which calls ended at
    # length", over a period, and that is a filter rather than a scan.
    op.create_index("ix_llm_traces_finish_reason", "llm_traces", ["finish_reason"])


def downgrade() -> None:
    op.drop_index("ix_llm_traces_finish_reason", table_name="llm_traces")
    op.drop_column("llm_traces", "response_chars")
    op.drop_column("llm_traces", "finish_reason")
