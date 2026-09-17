"""Bank receipts against the return, which is what rule 22 actually asks for.

The platform compared the bank against the sales register and called it done.
The rule asks for the return's sales including the tax on them, which is a
different right-hand side and a different question: money received that reaches
neither the books nor the declaration is a different finding from money that
reaches the books and not the declaration.

The existing comparison already carried Article 14, so it was written with this
rule in mind and pointed at the wrong side of it. Both now run from the one
classification of the credit side.

Revision ID: 3e7c1b52d8a9
Revises: 5d9a3e81c2f4
"""

from alembic import op

revision = "3e7c1b52d8a9"
down_revision = "5d9a3e81c2f4"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "BANK_RECEIPTS_VS_RETURN"),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every stored round."""
