"""A fifth origin: a question the figures raise that nothing predefined asks.

Every other origin needs somebody to have written the question first - a rule, a
bridge, an article, a description worth reading. This one is the investigation
looking at the figures Python computed and asking about a relationship between
them. Purchases well above sales breaks no rule and reconciles to the riyal, and
whether stock was being built or sales were not declared is the first thing an
auditor would ask on seeing the two totals together.

Revision ID: a4f7c2e81b63
Revises: f2c8a6d13b57
"""

from alembic import op

revision = "a4f7c2e81b63"
down_revision = "f2c8a6d13b57"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE cannot run inside a transaction block on older servers and is
    # not transactional on any of them, so it is issued on its own connection
    # with autocommit. IF NOT EXISTS makes a partially applied migration safe
    # to re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE signal_origin ADD VALUE IF NOT EXISTS 'ANALYTICAL_ENQUIRY'")


def downgrade() -> None:
    """Postgres cannot drop a value from an enum.

    Removing it would mean rebuilding the type and rewriting every column that
    uses it, which risks the data to undo something that costs nothing left in
    place: a value no row carries is inert. Rows that do carry it would have to
    be reassigned first, and there is no honest origin to reassign them to.
    """
