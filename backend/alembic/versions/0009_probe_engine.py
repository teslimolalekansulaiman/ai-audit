"""probes: a question held as a spec, and what each round measured

Revision ID: 7d3b9e14a852
Revises: 4a7f2c81e6d5
Create Date: 2026-08-26 03:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7d3b9e14a852"
down_revision: str | None = "4a7f2c81e6d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    probe_origin = postgresql.ENUM(
        "CATALOGUE", "AUDITOR", "MODEL_PROPOSED", name="probe_origin", create_type=False
    )
    probe_state = postgresql.ENUM(
        "PROPOSED", "ACCEPTED", "DISMISSED", name="probe_state", create_type=False
    )
    probe_outcome = postgresql.ENUM(
        "WITHIN", "FLAGGED", "MEASURED", "NOT_RUN", name="probe_outcome", create_type=False
    )
    probe_origin.create(op.get_bind(), checkfirst=True)
    probe_state.create(op.get_bind(), checkfirst=True)
    probe_outcome.create(op.get_bind(), checkfirst=True)

    # The spec is the record: a round re-executes what is stored rather than
    # regenerating it, which is what makes a probe's number reproducible after
    # whatever proposed it has moved on.
    op.create_table(
        "case_probes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("question", sa.Text(), server_default="", nullable=False),
        sa.Column("rationale", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "dataset_kind", postgresql.ENUM(name="dataset_kind", create_type=False), nullable=False
        ),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("origin", probe_origin, server_default="CATALOGUE", nullable=False),
        sa.Column("status", probe_state, server_default="ACCEPTED", nullable=False),
        sa.Column("proposed_by", sa.String(length=120), server_default="", nullable=False),
        sa.Column("model", sa.String(length=120), server_default="", nullable=False),
        sa.Column("prompt_version", sa.String(length=32), server_default="", nullable=False),
        sa.Column("trace_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", "key", name="uq_case_probe_key"),
    )
    op.create_index(op.f("ix_case_probes_case_id"), "case_probes", ["case_id"])

    op.create_table(
        "probe_results",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("round_id", sa.UUID(), nullable=False),
        sa.Column("probe_id", sa.UUID(), nullable=False),
        sa.Column("status", probe_outcome, nullable=False),
        sa.Column("measured", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("amount_matched", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("rows_matched", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rows_evaluated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column("skipped_reason", sa.Text(), nullable=True),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["round_id"], ["investigation_rounds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["probe_id"], ["case_probes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("round_id", "probe_id", name="uq_probe_result"),
    )
    op.create_index(op.f("ix_probe_results_round_id"), "probe_results", ["round_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_probe_results_round_id"), table_name="probe_results")
    op.drop_table("probe_results")
    op.drop_index(op.f("ix_case_probes_case_id"), table_name="case_probes")
    op.drop_table("case_probes")
    for name in ("probe_outcome", "probe_state", "probe_origin"):
        op.execute(f"DROP TYPE IF EXISTS {name}")
