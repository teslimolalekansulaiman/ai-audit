"""A case that can end, and a clock that can be stopped

Four changes, and each of them exists because the schema could not express
something an auditor already does.

**The ladder had no end.** Every audit ever completed sat at "Audit Report
Creation" for the rest of time, so a finished case and one still being drafted
were the same row in the caseload and neither could be counted. CASE_CLOSED is
the only status added: nothing reaches it on its own, because closing a case is
a decision somebody makes rather than a milestone the investigation passes.

**A reminder could not say it was one.** The response clock needs to know
whether the first and second reminders have gone out, and counting the
follow-up letters on a request gets that wrong the moment an auditor writes to
the taxpayer about something else - a clarification, a corrected template. That
letter would be counted as the first reminder and the rung it never satisfied
would fall silent. So the letter states its number and the clock reads that.

**The clock could not be stopped.** A taxpayer who asked for two more weeks and
was given them is not a non-responder, and a system that escalates them anyway
eventually records a determination about a silence that never happened. An
extension moves every rung by the days granted and carries the reason; a snooze
defers the interruption and changes no state at all.

**What the auditor decided had nowhere to go.** non_response_determinations
holds the position taken at the end of the standard, with the outstanding items
and the coverage cost frozen as they stood - the report has to say what was
missing when somebody concluded, not what is missing now.

There is no amount column on that table and this is deliberate. The Law sets a
ceiling; the amount follows a published classification of violations and
penalties, and is imposed by a decision this platform is no part of. A column
here would invite a number nobody is entitled to compute.

Revision ID: 9a24e7c1b3f8
Revises: d58e3b04f71c
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "9a24e7c1b3f8"
down_revision = "d58e3b04f71c"
branch_labels = None
depends_on = None


TREATMENTS = (
    "ASSESS_ON_AVAILABLE",
    "NO_ADJUSTMENT",
    "REFER_ADDITIONAL_MEASURES",
    "OTHER",
)
POSITIONS = ("NOT_APPLICABLE", "TO_BE_DETERMINED", "REFERRED")
LIMBS = ("RECORDS_NOT_RETAINED", "OFFICIALS_OBSTRUCTED", "ANOTHER_PROVISION_BREACHED")


def upgrade() -> None:
    # The value is only added here, never used in this transaction, which is
    # what lets ALTER TYPE run inside Alembic's own transaction on PG 12+.
    op.execute("ALTER TYPE case_status ADD VALUE IF NOT EXISTS 'CASE_CLOSED'")

    op.add_column("correspondence", sa.Column("reminder_number", sa.Integer(), nullable=True))

    op.add_column("taxpayer_requests", sa.Column("extension_until", sa.Date(), nullable=True))
    op.add_column(
        "taxpayer_requests",
        sa.Column("extension_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column("taxpayer_requests", sa.Column("snoozed_until", sa.Date(), nullable=True))
    op.add_column(
        "taxpayer_requests",
        sa.Column("snooze_reason", sa.Text(), nullable=False, server_default=""),
    )

    bind = op.get_bind()
    for values, name in (
        (TREATMENTS, "non_response_treatment"),
        (POSITIONS, "penalty_position"),
        (LIMBS, "penalty_limb"),
    ):
        postgresql.ENUM(*values, name=name).create(bind, checkfirst=True)

    # create_type=False on the column types: the three above already exist by
    # the time the table is built, and letting create_table make them a second
    # time is a DuplicateObject on a fresh database.
    treatment = postgresql.ENUM(*TREATMENTS, name="non_response_treatment", create_type=False)
    position = postgresql.ENUM(*POSITIONS, name="penalty_position", create_type=False)
    limb = postgresql.ENUM(*LIMBS, name="penalty_limb", create_type=False)

    op.create_table(
        "non_response_determinations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("days_elapsed", sa.Integer(), nullable=False),
        sa.Column(
            "outstanding",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "reminders",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "coverage",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("effect", sa.Text(), nullable=False, server_default=""),
        sa.Column("basis", sa.Text(), nullable=False),
        sa.Column("treatment", treatment, nullable=False),
        sa.Column("treatment_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("penalty_position", position, nullable=False),
        sa.Column("penalty_limb", limb, nullable=True),
        sa.Column("penalty_note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "citations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("decided_by", sa.String(length=120), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["request_id"], ["taxpayer_requests.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("request_id", name="uq_determination_request"),
    )
    op.create_index(
        op.f("ix_non_response_determinations_case_id"),
        "non_response_determinations",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_non_response_determinations_request_id"),
        "non_response_determinations",
        ["request_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_non_response_determinations_request_id"), table_name="non_response_determinations")
    op.drop_index(op.f("ix_non_response_determinations_case_id"), table_name="non_response_determinations")
    op.drop_table("non_response_determinations")
    for name in ("penalty_limb", "penalty_position", "non_response_treatment"):
        postgresql.ENUM(name=name).drop(op.get_bind(), checkfirst=True)

    op.drop_column("taxpayer_requests", "snooze_reason")
    op.drop_column("taxpayer_requests", "snoozed_until")
    op.drop_column("taxpayer_requests", "extension_reason")
    op.drop_column("taxpayer_requests", "extension_until")
    op.drop_column("correspondence", "reminder_number")

    # CASE_CLOSED stays. Postgres cannot remove a value from an enum type
    # without rewriting it, and a downgrade that rewrote case_status would have
    # to decide what becomes of the cases already sitting at it. Leaving the
    # value in place is inert; guessing a status for a closed audit is not.
