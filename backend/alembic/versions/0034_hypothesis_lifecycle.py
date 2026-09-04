"""the investigation's own unit of work, and the gate it moves through

Until now the investigative pipeline wrote to agent_runs and agent_findings and
stopped there: a run happened, findings were listed, and nothing carried the
question itself. That made three things impossible. A question could not
survive its round, so what was unresolved in round 1 had to be rediscovered in
round 2. A question that no rule asks - two documents disagreeing, or the
auditor simply noticing something - had nowhere to live, because everything
downstream hung off a flag. And there was no record of what was refused: a
model proposing a conclusion it had not earned was blocked silently, which
looks identical to a model that never overreached.

So the hypothesis becomes a row. It carries where the reason to look came from
(four origins, two of which need no model at all), the state it has reached,
every state it passed through including the moves that were refused, and the
evidence grade computed from what actually ran. Each specialist's answer is
stored separately rather than merged, because the challenger's objection only
means something while it is still separately readable.

evidence_observations is the Evidence Reviewer's record: what it read in a
document's narrative text - any document, not only invoices - and the words it
read it from, so a reading that cannot be found in its source can be marked
unverified rather than counted.

Revision ID: c41f8a2b90d7
Revises: a956c956f140
Create Date: 2026-09-04 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c41f8a2b90d7"
down_revision: str | None = "a956c956f140"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


SIGNAL_ORIGIN = postgresql.ENUM(
    "DETERMINISTIC_EXCEPTION",
    "CROSS_DOCUMENT_OBSERVATION",
    "RECONCILIATION_DIFFERENCE",
    "AUDITOR_RAISED",
    name="signal_origin",
    create_type=False,
)
HYPOTHESIS_STATE = postgresql.ENUM(
    "PROPOSED",
    "TESTING",
    "SUPPORTED",
    "REFUTED",
    "UNRESOLVED",
    "CONFIRMED",
    "DISMISSED",
    name="hypothesis_state",
    create_type=False,
)
SPECIALIST_ROLE = postgresql.ENUM(
    "INVESTIGATOR",
    "CHALLENGER",
    "EVIDENCE_REVIEWER",
    "VAT_LAWYER",
    name="specialist_role",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    SIGNAL_ORIGIN.create(bind, checkfirst=True)
    HYPOTHESIS_STATE.create(bind, checkfirst=True)
    SPECIALIST_ROLE.create(bind, checkfirst=True)

    # A finding confirmed from a hypothesis is not the same claim as one
    # confirmed from a flag, so it gets its own origin rather than being
    # reported as though a rule had fired on a population.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE finding_origin ADD VALUE IF NOT EXISTS 'INVESTIGATION_CONFIRMED'")

    op.create_table(
        "hypotheses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "round_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("investigation_rounds.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("opened_round", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("origin", SIGNAL_ORIGIN, nullable=False),
        sa.Column("signal_refs", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("signal_statement", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "flag_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_flags.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("signal_key", sa.String(160), nullable=False, server_default=""),
        sa.Column("statement", sa.Text(), nullable=False, server_default=""),
        sa.Column("prediction", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", HYPOTHESIS_STATE, nullable=False, server_default="PROPOSED"),
        sa.Column("state_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("history", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "evidence_grade",
            postgresql.ENUM(name="evidence_grade", create_type=False),
            nullable=True,
        ),
        sa.Column("grade_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("would_settle_it", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("priority", postgresql.ENUM(name="priority", create_type=False), nullable=True),
        sa.Column("priority_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="System"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_by", sa.String(120), nullable=False, server_default=""),
    )
    op.create_index("ix_hypotheses_case_id", "hypotheses", ["case_id"])
    op.create_index("ix_hypotheses_round_id", "hypotheses", ["round_id"])
    op.create_index("ix_hypotheses_origin", "hypotheses", ["origin"])
    op.create_index("ix_hypotheses_flag_id", "hypotheses", ["flag_id"])
    op.create_index("ix_hypotheses_state", "hypotheses", ["state"])

    op.create_table(
        "hypothesis_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "hypothesis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hypotheses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("specialist", SPECIALIST_ROLE, nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("disposition", sa.Text(), nullable=False, server_default=""),
        sa.Column("accepted", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("model_role", sa.String(64), nullable=False, server_default=""),
        sa.Column("adapter", sa.String(64), nullable=False, server_default=""),
        sa.Column("model", sa.String(128), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_hypothesis_assessments_hypothesis_id", "hypothesis_assessments", ["hypothesis_id"])

    op.create_table(
        "evidence_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "hypothesis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hypotheses.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("case_documents.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("locator", sa.String(160), nullable=False, server_default=""),
        sa.Column("reading", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("bearing", sa.String(16), nullable=False, server_default="NEUTRAL"),
        sa.Column("model_role", sa.String(64), nullable=False, server_default=""),
        sa.Column("adapter", sa.String(64), nullable=False, server_default=""),
        sa.Column("model", sa.String(128), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_evidence_observations_case_id", "evidence_observations", ["case_id"])
    op.create_index("ix_evidence_observations_hypothesis_id", "evidence_observations", ["hypothesis_id"])
    op.create_index("ix_evidence_observations_document_id", "evidence_observations", ["document_id"])
    op.create_index("ix_evidence_observations_dataset_id", "evidence_observations", ["dataset_id"])

    # The three places an existing row needs to point back at the question it
    # belongs to. All nullable: a run can sweep without working one hypothesis,
    # a request item can answer a flag, and a finding can come from either.
    op.add_column("agent_runs", sa.Column("hypothesis_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_agent_runs_hypothesis_id",
        "agent_runs",
        "hypotheses",
        ["hypothesis_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_agent_runs_hypothesis_id", "agent_runs", ["hypothesis_id"])

    op.add_column("request_items", sa.Column("hypothesis_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_request_items_hypothesis_id",
        "request_items",
        "hypotheses",
        ["hypothesis_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_request_items_hypothesis_id", "request_items", ["hypothesis_id"])

    op.add_column("findings", sa.Column("hypothesis_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_findings_hypothesis_id",
        "findings",
        "hypotheses",
        ["hypothesis_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_findings_hypothesis_id", "findings", ["hypothesis_id"])


def downgrade() -> None:
    op.drop_index("ix_findings_hypothesis_id", table_name="findings")
    op.drop_constraint("fk_findings_hypothesis_id", "findings", type_="foreignkey")
    op.drop_column("findings", "hypothesis_id")

    op.drop_index("ix_request_items_hypothesis_id", table_name="request_items")
    op.drop_constraint("fk_request_items_hypothesis_id", "request_items", type_="foreignkey")
    op.drop_column("request_items", "hypothesis_id")

    op.drop_index("ix_agent_runs_hypothesis_id", table_name="agent_runs")
    op.drop_constraint("fk_agent_runs_hypothesis_id", "agent_runs", type_="foreignkey")
    op.drop_column("agent_runs", "hypothesis_id")

    op.drop_index("ix_evidence_observations_dataset_id", table_name="evidence_observations")
    op.drop_index("ix_evidence_observations_document_id", table_name="evidence_observations")
    op.drop_index("ix_evidence_observations_hypothesis_id", table_name="evidence_observations")
    op.drop_index("ix_evidence_observations_case_id", table_name="evidence_observations")
    op.drop_table("evidence_observations")

    op.drop_index("ix_hypothesis_assessments_hypothesis_id", table_name="hypothesis_assessments")
    op.drop_table("hypothesis_assessments")

    op.drop_index("ix_hypotheses_state", table_name="hypotheses")
    op.drop_index("ix_hypotheses_flag_id", table_name="hypotheses")
    op.drop_index("ix_hypotheses_origin", table_name="hypotheses")
    op.drop_index("ix_hypotheses_round_id", table_name="hypotheses")
    op.drop_index("ix_hypotheses_case_id", table_name="hypotheses")
    op.drop_table("hypotheses")

    bind = op.get_bind()
    SPECIALIST_ROLE.drop(bind, checkfirst=True)
    HYPOTHESIS_STATE.drop(bind, checkfirst=True)
    SIGNAL_ORIGIN.drop(bind, checkfirst=True)
    # finding_origin keeps INVESTIGATION_CONFIRMED: Postgres cannot remove a
    # value from an enum, and recreating the type would rewrite every findings
    # row to drop a value no row can be using if this migration is reversible.
