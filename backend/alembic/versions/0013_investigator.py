"""the investigative agent: runs, findings, and the decision that outranks them

Revision ID: 5f2a8c93e174
Revises: 9c1e4a76bd30
Create Date: 2026-08-27 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5f2a8c93e174"
down_revision: str | None = "9c1e4a76bd30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    evidence_grade = postgresql.ENUM(
        "CORROBORATED",
        "SUPPORTED",
        "UNTESTED",
        "CONTESTED",
        name="evidence_grade",
        create_type=False,
    )
    agent_run_status = postgresql.ENUM(
        "RUNNING", "COMPLETED", "FAILED", name="agent_run_status", create_type=False
    )
    evidence_grade.create(op.get_bind(), checkfirst=True)
    agent_run_status.create(op.get_bind(), checkfirst=True)

    # One execution of the pipeline against one round. Holds what was asked of
    # the model and what came back at every stage, so a finding can be read
    # back to the call that produced it rather than taken on trust.
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("round_id", sa.UUID(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("status", agent_run_status, server_default="RUNNING", nullable=False),
        sa.Column("model", sa.String(length=120), server_default="", nullable=False),
        sa.Column("adapter", sa.String(length=64), server_default="", nullable=False),
        sa.Column("prompt_versions", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("anomalies_considered", sa.Integer(), server_default="0", nullable=False),
        sa.Column("clusters", sa.Integer(), server_default="0", nullable=False),
        sa.Column("hypotheses", sa.Integer(), server_default="0", nullable=False),
        # Every tool call the run made, in order. This is what an evidence grade
        # is derived from - a claim of having tested something has to be backed
        # by a call that ran.
        sa.Column("tool_calls", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("guard_report", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("stand_in", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["round_id"], ["investigation_rounds.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_agent_runs_case_id"), "agent_runs", ["case_id"])
    op.create_index(op.f("ix_agent_runs_round_id"), "agent_runs", ["round_id"])

    # Kept in its own table rather than alongside rule flags. A model's reading
    # and a measured exception must never be able to occupy the same row, or
    # they will eventually be read as the same kind of thing.
    op.create_table(
        "agent_findings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("statement", sa.Text(), server_default="", nullable=False),
        sa.Column("cluster", sa.String(length=64), server_default="", nullable=False),
        # The measured observations this started from. References, not figures.
        sa.Column("anomaly_refs", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("hypothesis", sa.Text(), server_default="", nullable=False),
        # Each prediction with the tool call that tested it and what came back.
        sa.Column("predictions", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("supporting", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("contradicting", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("alternative_explanation", sa.Text(), server_default="", nullable=False),
        # Derived in Python from the tool-call record, never set by the model.
        sa.Column("evidence_grade", evidence_grade, nullable=False),
        sa.Column("grade_reason", sa.Text(), server_default="", nullable=False),
        # DocumentKind values, so missing evidence can populate a request.
        sa.Column("missing_evidence", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        # Null while no regulation source is configured. An issue is allowed to
        # have no citable basis; it is not allowed to have an invented one.
        sa.Column("regulatory_basis", sa.Text(), nullable=True),
        sa.Column("recommended_action", sa.Text(), server_default="", nullable=False),
        sa.Column("challenged", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_by", sa.String(length=120), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_agent_findings_case_id"), "agent_findings", ["case_id"])
    op.create_index(op.f("ix_agent_findings_run_id"), "agent_findings", ["run_id"])

    # The whole integration. An agent finding reaches a report only by an
    # auditor deciding on it, through the path that already existed, which is
    # what makes "the AI does not decide" structural rather than stated.
    op.add_column("flag_decisions", sa.Column("agent_finding_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_flag_decisions_agent_finding",
        "flag_decisions",
        "agent_findings",
        ["agent_finding_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_flag_decisions_agent_finding", "flag_decisions", type_="foreignkey")
    op.drop_column("flag_decisions", "agent_finding_id")
    op.drop_index(op.f("ix_agent_findings_run_id"), table_name="agent_findings")
    op.drop_index(op.f("ix_agent_findings_case_id"), table_name="agent_findings")
    op.drop_table("agent_findings")
    op.drop_index(op.f("ix_agent_runs_round_id"), table_name="agent_runs")
    op.drop_index(op.f("ix_agent_runs_case_id"), table_name="agent_runs")
    op.drop_table("agent_runs")
    for name in ("agent_run_status", "evidence_grade"):
        op.execute(f"DROP TYPE IF EXISTS {name}")
