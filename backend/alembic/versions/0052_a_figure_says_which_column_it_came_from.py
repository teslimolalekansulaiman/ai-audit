"""What the sweep's two figures were summed from.

The regulatory pass stopped being a thing that only read the two registers some
time ago: a provision can engage the books, the bank statement or a customs
declaration, and every one of those states its money in different columns. The
valuation did not follow. It queried the register table whatever population the
article had actually read, matched none of the rows on any of the others, and
recorded the exposure as zero - which on a screen ordered by tax at stake put
every such candidate at the bottom looking like a population worth nothing.

This is the other half of the fix. The figures now come from the table the rows
came out of, and this column says which columns they were summed from, in the
words that population states them in. It also carries the case the register
never had: a bank line and a trial balance account state no VAT at all, so the
tax figure there is not a measurement and the sentence says so rather than
letting a zero be read as tax that was looked for and found to be nil.

Revision ID: 4b7e91c0d523
Revises: 9d4c2ae70f16
"""

import sqlalchemy as sa
from alembic import op

revision = "4b7e91c0d523"
down_revision = "9d4c2ae70f16"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Empty on every row a previous sweep wrote, and read as "this sweep did
    # not record a basis" rather than backfilled with a guess: the rows those
    # candidates were valued from are not knowable from here, and inventing a
    # basis for them would put a sentence an auditor can cite onto a figure
    # nobody checked.
    op.add_column(
        "regulatory_candidates",
        sa.Column("valued_on", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("regulatory_candidates", "valued_on")
