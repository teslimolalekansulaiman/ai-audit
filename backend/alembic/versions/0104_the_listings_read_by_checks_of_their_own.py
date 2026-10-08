"""The purchase listings, read by checks of their own.

The exempt and reverse-charge listings were parsed, compared with their boxes,
and read by no check: a duplicate line, a line with no date, a purchase filed
as exempt that carries tax - none of it was looked for. The register's checks
now run over each listing, with those about tax a supplier charged declining by
name, and their results need a category each, because a section's count of
lines is its own file's.

Revision ID: f9f8dad5e97f
Revises: f089ef90e604
"""

from alembic import op

revision = "f9f8dad5e97f"
down_revision = "f089ef90e604"
branch_labels = None
depends_on = None

_CATEGORIES: tuple[str, ...] = ("EXEMPT_PURCHASES", "REVERSE_CHARGE_PURCHASES")


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for value in _CATEGORIES:
            op.execute(f"ALTER TYPE rule_category ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing to take off.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, and a value no row carries is inert.
    """
