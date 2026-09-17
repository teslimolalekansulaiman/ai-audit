"""The two import regimes, each against the box that declares it.

The platform compared import VAT against the return and had never compared
import value, which is where an excess deduction actually shows up.

Two comparisons and not one, because the return holds two boxes and the tax
moves differently through each. VAT collected at the border is paid and then
reclaimed; VAT deferred is declared and reclaimed in the same return and never
leaves the taxpayer's hands. A single comparison against both boxes together
would net one regime's shortfall against the other's excess and report a case
that ties while both halves are real.

Revision ID: 2f8b5c91d4a7
Revises: 7a3d18ecb640
"""

from alembic import op

revision = "2f8b5c91d4a7"
down_revision = "7a3d18ecb640"
branch_labels = None
depends_on = None

#: The reconciliation kind is a Postgres enum, so a comparison that exists only
#: in Python is one that raises the first time a round tries to store it.
_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "IMPORTS_PAID_VS_RETURN"),
    ("reconciliation_kind", "IMPORTS_DEFERRED_VS_RETURN"),
)


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, which risks the stored rounds to undo
    something that costs nothing left in place: a value no row carries is inert.
    """
