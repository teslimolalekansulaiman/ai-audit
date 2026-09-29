"""The penalty the auditor set, and a notice meant for publication.

Two ends of the same tail. After the ladder has been climbed and nobody has
answered, the department publishes a notice and generates the audit report with
a penalty on it.

**The notice** is a correspondence kind. It shares that table because the
question a case file answers is what has gone out about this taxpayer, and an
answer split across two tables is one an auditor has to assemble. What it does
not share is a reader. It is drafted here, approved here, and marked sent when
somebody has published it - which this platform does not do and does not claim
to. A sent row says an auditor published it and is telling the case file so,
exactly as it already does for every letter this platform never posted either.

**The penalty** needs its own paragraph, because the rule it looks like it
breaks is a real one. Nothing in this platform computes a penalty: the Law sets
a ceiling, the amount follows a published classification of violations, and the
decision belongs to a process this platform is not part of. A figure this engine
derived would be a number nobody is entitled to, and a number in a draft is a
number that gets quoted.

What these columns hold is not that. It is what the auditor typed, with the
reason they gave, on the screen that generates the report - a recorded human
decision, the same kind of fact as the treatment and the basis already stored
beside a determination. The platform proposes none, suggests none and checks
none against a schedule it does not hold. It asks, keeps what it was told, and
labels it as theirs.

On the report rather than beside it, so a file holding two drafts says what each
of them stated. An auditor who revised the figure revised it in a version
somebody can read.

Revision ID: b6e4a28d1f73
Revises: a1c93e7f5b26
"""

import sqlalchemy as sa
from alembic import op

revision = "b6e4a28d1f73"
down_revision = "a1c93e7f5b26"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE correspondence_type ADD VALUE IF NOT EXISTS 'PUBLIC_NOTICE'")

    op.add_column(
        "audit_reports",
        sa.Column(
            "penalty_position",
            sa.Enum(name="penalty_position", create_type=False),
            nullable=False,
            server_default="TO_BE_DETERMINED",
        ),
    )
    op.add_column("audit_reports", sa.Column("penalty_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("audit_reports", sa.Column("penalty_reason", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("audit_reports", "penalty_reason")
    op.drop_column("audit_reports", "penalty_amount")
    op.drop_column("audit_reports", "penalty_position")
    # The enum value stays. A value no row carries is inert, and rebuilding the
    # type to remove one would rewrite every letter on every case.
