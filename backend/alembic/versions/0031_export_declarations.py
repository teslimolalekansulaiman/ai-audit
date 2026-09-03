"""the other direction of the customs register: exports, read the same way

Revision ID: e6f4a1c92d38
Revises: d5b28c30e714
Create Date: 2026-09-03 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6f4a1c92d38"
down_revision: str | None = "d5b28c30e714"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Imports and exports come off the same declaration system and share almost
    # every column, so they share a table the way the two invoice registers do:
    # the dataset's kind says which direction the goods went. The table and two
    # of its columns were named for the direction we happened to build first.
    op.rename_table("import_declarations", "customs_declarations")
    op.alter_column("customs_declarations", "importer_name", new_column_name="trader_name")
    op.alter_column("customs_declarations", "importer_vatin", new_column_name="trader_vatin")

    op.execute("ALTER INDEX import_declarations_pkey RENAME TO customs_declarations_pkey")
    for old, new in (
        ("ix_import_declarations_dataset_id", "ix_customs_declarations_dataset_id"),
        ("ix_import_declarations_declaration_number", "ix_customs_declarations_declaration_number"),
        ("ix_import_declarations_provisional_number", "ix_customs_declarations_provisional_number"),
        ("ix_import_declarations_declaration_date", "ix_customs_declarations_declaration_date"),
    ):
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")

    # A declaration is filed under the Hijri calendar and exported beside its
    # Gregorian date. Kept as text: read as a Gregorian year, 1447 is six
    # centuries before the period under audit, and every cut-off check would
    # compare against it without a word.
    op.add_column("customs_declarations", sa.Column("hijri_date", sa.String(32), nullable=True))
    op.add_column(
        "customs_declarations", sa.Column("invoice_quantity", sa.Numeric(18, 6), nullable=True)
    )
    op.add_column("customs_declarations", sa.Column("invoice_currency", sa.String(64), nullable=True))

    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE document_kind ADD VALUE IF NOT EXISTS 'CUSTOMS_EXPORT'")
        op.execute("ALTER TYPE dataset_kind ADD VALUE IF NOT EXISTS 'CUSTOMS_EXPORT'")
        # Its own category, for the same reason imports have one: what an export
        # register answers is whether a zero-rated sale actually left, which is
        # not a question about the sales register it was invoiced on.
        op.execute("ALTER TYPE rule_category ADD VALUE IF NOT EXISTS 'EXPORTS'")


def downgrade() -> None:
    op.drop_column("customs_declarations", "invoice_currency")
    op.drop_column("customs_declarations", "invoice_quantity")
    op.drop_column("customs_declarations", "hijri_date")
    for new, old in (
        ("ix_customs_declarations_dataset_id", "ix_import_declarations_dataset_id"),
        ("ix_customs_declarations_declaration_number", "ix_import_declarations_declaration_number"),
        ("ix_customs_declarations_provisional_number", "ix_import_declarations_provisional_number"),
        ("ix_customs_declarations_declaration_date", "ix_import_declarations_declaration_date"),
    ):
        op.execute(f"ALTER INDEX {new} RENAME TO {old}")
    op.execute("ALTER INDEX customs_declarations_pkey RENAME TO import_declarations_pkey")
    op.alter_column("customs_declarations", "trader_vatin", new_column_name="importer_vatin")
    op.alter_column("customs_declarations", "trader_name", new_column_name="importer_name")
    op.rename_table("customs_declarations", "import_declarations")
    # The added enum values stay: Postgres cannot drop one in use, and rewriting
    # the types would rewrite every document, dataset and rule result on every case.
