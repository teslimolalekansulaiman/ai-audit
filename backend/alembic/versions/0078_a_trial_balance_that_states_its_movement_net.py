"""A trial balance that states its movement as one signed column.

There is no standard trial balance. The schema knew one shape - debit and
credit columns for each of the opening, the movement and the closing - and a
file writing any tier as a single signed figure had, as far as the engine was
concerned, no such column at all. That is not a small file: an export writing
الرصيد الافتتاحي once instead of twice is an ordinary export, and what it got
was a confirmation screen over columns nothing could name and a structure check
reporting four declared fields absent.

Three of the four shapes need no column here. A signed *balance* splits back
into a debit and a credit exactly, because a balance is a position and a
position stands on one side: -5,000 is a credit of 5,000 and there is no second
reading. A movement column with a Dr/Cr marker beside it splits exactly too,
the marker being the file's own statement of the side. So all three land in the
six columns that already exist, and every check above them runs unchanged.

The fourth does need one, and the reason it does is the reason this column is
separate rather than folded into ``period_debit``. A single unmarked signed
movement is the two sides already cancelled against each other. An account
billed a million and settled a million moved by nothing, and no arithmetic
recovers the million. The comparisons that need one side alone - what customers
were billed, what stock went out - read the movement columns precisely because
a figure there was stated by the file rather than inferred by us. Written into
those columns, a net figure would be reported as a gross one and the difference
would look like a finding about the taxpayer. Held here, they find nothing,
decline, and say that the file states the movement net.

Revision ID: c4f7a2d81b93
Revises: b6e4a28d1f73
"""

import sqlalchemy as sa
from alembic import op

revision = "c4f7a2d81b93"
down_revision = "b6e4a28d1f73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ledger_accounts", sa.Column("period_net", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("ledger_accounts", "period_net")
