"""Which exclusion took a deposit out, by name rather than by wording

Rule 22 compares bank deposits with declared sales "excluding inter-account
transfers, owners' deposits, and financing". Three exclusions, and the
comparison could not report any of them: a deposit read as something other than
payment for a supply was grouped on the free text the reading happened to carry,
so "Insurance payout", "Insurance proceeds" and "Refund from insurer" arrived as
three exclusions of one thing - and nothing said which of them the rule
authorises and which is a judgement the rule does not make.

That distinction is the point of the column. A bridge that closes because SAR
368m came out under "inter-account transfers" is a document an auditor can check
against the rule. One that closes because the same money came out under four
headings a reader invented is not, and the two look identical on screen.

Empty for every row written before this, and that is the correct value rather
than a backfill: which exclusion applied is a reading of the description, and
Python guessing one from stored free text would be exactly the keyword matching
this platform removed from the deductibility check. Those readings report as
excluded under nothing, which is true - and re-reading them fills it.

Revision ID: b41d7e29c8a5
Revises: c7f3a891d4e6
"""

import sqlalchemy as sa
from alembic import op

revision = "b41d7e29c8a5"
down_revision = "c7f3a891d4e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "receipt_readings",
        sa.Column("disqualifier", sa.String(32), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("receipt_readings", "disqualifier")
