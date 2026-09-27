"""The taxpayer's own import and export listings are compared to something.

Both slots were added to the pack, parsed into datasets and reached by the rules
layer - and no comparison read either. So a case holding the taxpayer's own
export listing had one answer available about exports, and it was about customs
declarations: a different document, filed by a different party, saying a
different thing.

Four comparisons, because each listing puts two separate questions. Against the
customs file it asks whether the taxpayer's account of what crossed the border
matches what the border recorded - a question about the movement. Against their
own register it asks whether what they say they exported is in what they say
they sold - a question about their bookkeeping. A listing that agrees with
customs and disagrees with the register is a different problem from the reverse,
and one comparison could not tell them apart.

Revision ID: d5a81f3c60b7
Revises: c41f7a2e9b83
"""

from alembic import op

revision = "d5a81f3c60b7"
down_revision = "c41f7a2e9b83"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "TAXPAYER_EXPORTS_VS_CUSTOMS"),
    ("reconciliation_kind", "TAXPAYER_EXPORTS_VS_SALES"),
    ("reconciliation_kind", "TAXPAYER_IMPORTS_VS_CUSTOMS"),
    ("reconciliation_kind", "TAXPAYER_IMPORTS_VS_PURCHASES"),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off - a value no row carries is inert, and rebuilding the
    type to remove one would rewrite every stored round."""
