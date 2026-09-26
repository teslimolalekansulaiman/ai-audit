"""A verdict on one transaction, beside the decision over the population

A group of twelve is two different jobs depending on the group. Twelve catering
lines carrying one description are one argument and are approved together;
twelve lines under "private or non-business" are twelve, and the seventh is the
one with a contract behind it.

Until now an auditor could do the first and only half of the second. A row could
be taken out of the decision with a reason, or moved to another group, and that
was the whole vocabulary - so "I looked at this one and it is fine", "I looked
at this one and I need the taxpayer's answer" and "I looked at this one and I
still cannot tell" all came out as the same exclusion, and the group could not
say which of its rows anybody had actually worked.

Two things are added, and the first is what makes the second safe.

``DECIDE`` joins ``EXCLUDE`` and ``MOVE`` on ``override_action``. It is a third
kind of act, not a variant of the first: excluding says which decision a row
belongs to, and deciding says what the row is.

``row_verdict`` holds the answer - confirmed, not a finding, ask the taxpayer,
could not determine. Three of the four also take the row out of the finding the
group would raise, and that stays the exclusion's job: the money and the letter
already follow what is still selected, and a verdict that recomputed either
would be a second answer to a question already answered.

Nullable, because it is null on every row written before this and on every
exclusion and move after it. There is nothing to backfill: an auditor who
excluded a row recorded an exclusion, and inventing a verdict for it would put
words in their mouth.

``UNDETERMINED`` is deliberately not the reading's own "could not determine" and
must never be counted with it. The reading's is a description that does not say
enough - work nobody has started. This one is an auditor who read the
description, the amount and the counterparty and still could not settle it -
work finished that now needs a letter.

Revision ID: c41f7a2e9b83
Revises: b8d43f1e9c27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c41f7a2e9b83"
down_revision: str | None = "b8d43f1e9c27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VERDICT = sa.Enum(
    "CONFIRMED",
    "NOT_A_FINDING",
    "ASK_TAXPAYER",
    "UNDETERMINED",
    name="row_verdict",
)


def upgrade() -> None:
    # Outside the transaction the rest of the migration runs in: Postgres will
    # not add a value to an enum and use it in the same one.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE override_action ADD VALUE IF NOT EXISTS 'DECIDE'")

    VERDICT.create(op.get_bind(), checkfirst=True)
    op.add_column("reading_row_overrides", sa.Column("verdict", VERDICT, nullable=True))


def downgrade() -> None:
    op.drop_column("reading_row_overrides", "verdict")
    VERDICT.drop(op.get_bind(), checkfirst=True)
    # DECIDE stays on override_action. Postgres cannot remove an enum value,
    # and any row carrying it would be orphaned by a type that no longer has
    # it - so the rows go with the column above and the value is left behind.
