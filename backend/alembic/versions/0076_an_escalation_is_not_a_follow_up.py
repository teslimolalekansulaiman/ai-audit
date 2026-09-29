"""An escalation, and an escalation to an officer of the company, are their own kinds.

Every rung of the ladder was filed as a follow-up request, because when the
standard had two rungs they genuinely were the same letter twice. With five they
are not: the third quotes the obligation to cooperate and says what happens if
nothing arrives, and the last two are addressed past the correspondence to the
finance officer and the chief executive.

The kinds exist for the sent list rather than for the composer. An auditor or a
manager asking "how far has this gone" is asking whether anybody wrote to the
chief executive, and a timeline showing five letters all headed "follow-up on
information request" cannot answer that.

Revision ID: a1c93e7f5b26
Revises: f4b8d6e2a913
"""

from alembic import op

revision = "a1c93e7f5b26"
down_revision = "f4b8d6e2a913"
branch_labels = None
depends_on = None

_VALUES: tuple[str, ...] = ("ESCALATION", "EXECUTIVE_ESCALATION")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for value in _VALUES:
            op.execute(f"ALTER TYPE correspondence_type ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every letter on every case."""
