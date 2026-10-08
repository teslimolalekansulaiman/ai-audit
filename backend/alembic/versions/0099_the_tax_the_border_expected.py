"""The tax the border expected.

The authority's customs VAT extract states, per declaration, the VAT that was
due and the VAT that was collected - and no value. It could not be read: the
value was required, nothing supplied it, and the declaration number was headed
in an abbreviation the vocabulary did not know.

Two columns. The VAT due, which is what separates an import whose tax was
deferred to the return from one that bore none - collected nothing is a
deferral only where something was due. And whether a declaration's value was
derived, as the VAT due at the standard rate, because the extract stated none:
every figure built on it then says that it rests on arithmetic.

Revision ID: 11f442a140a2
Revises: d854181337b0
"""

import sqlalchemy as sa

from alembic import op

revision = "11f442a140a2"
down_revision = "d854181337b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customs_declarations", sa.Column("expected_vat", sa.Numeric(18, 2), nullable=True))
    op.add_column(
        "customs_declarations",
        sa.Column("value_derived", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("customs_declarations", "value_derived")
    op.drop_column("customs_declarations", "expected_vat")
