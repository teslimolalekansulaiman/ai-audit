"""A case opened before its trade was known.

The registration form lets a case open with no business activity, because a
case is sometimes raised before anybody knows the sector. Nothing let the
activity be recorded afterwards, and every reading is asked against it: whether
a purchase was for the taxable activity, whether a receipt was for a supply the
business makes, whether what it buys fits what it sells. A case opened without
one had every reading asked of a business with no trade, and the only remedy
was to open the case again.

The activity can now be recorded from the case, and the change is written on the
case's history: a reading confirmed before it was asked of a different trade
from one confirmed after it.

Revision ID: 9e39f291c112
Revises: 9b8d46db9496
"""

from alembic import op

revision = "9e39f291c112"
down_revision = "9b8d46db9496"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (("event_type", "ACTIVITY_RECORDED"),)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every event on every case."""
