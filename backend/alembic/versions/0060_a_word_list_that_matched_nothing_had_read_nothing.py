"""The check that looks for restricted expenditure passed over a register full of it.

Seven English words against seventy-eight Arabic descriptions. It matched none
of them and reported "No descriptions suggesting non-deductible input VAT -
evaluated over 78 rows", on a file where thirty-nine of those lines carried SAR
19,542.25 of input tax, a quarter of the refund claimed.

The judgement moves to the classifier, asked once per description and settled
by an auditor, the way the bank wordings already are. This adds the event that
records the attempt - including the three outcomes that read nothing, because a
description with no reading against it otherwise means any of four things and
says none of them.

Revision ID: 7d8e21c4b6f0
Revises: c1a7f43e9d28
"""

from alembic import op

revision = "7d8e21c4b6f0"
down_revision = "c1a7f43e9d28"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (("event_type", "PURCHASES_READ"),)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every event on every case."""
