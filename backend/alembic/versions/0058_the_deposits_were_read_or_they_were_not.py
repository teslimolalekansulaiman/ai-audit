"""A wording with no reading against it used to mean any of four things.

The credit side of a bank statement is read by a model, once per distinct
wording, and rule 22's comparisons wait on the result. When nothing came back
the screen said the wording was not read - and that one phrase covered a case
whose rounds had never run, a round that ran with no model connected, and a
round whose read threw. Only the first of those resolves itself by waiting.

So the read records what came of it, every time, including the three outcomes
that produce no readings at all. This is the event type that carries it.

Revision ID: 9b4f2ac71e35
Revises: 3e7c1b52d8a9
"""

from alembic import op

revision = "9b4f2ac71e35"
down_revision = "3e7c1b52d8a9"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (("event_type", "DEPOSITS_READ"),)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every event on every case."""
