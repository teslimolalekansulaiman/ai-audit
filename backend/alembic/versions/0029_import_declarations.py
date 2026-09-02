"""import declarations as data, and the columns a file carried that we do not read

Revision ID: c4a71f9e2b03
Revises: b8c34e57d902
Create Date: 2026-09-02 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4a71f9e2b03"
down_revision: str | None = "b8c34e57d902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Import declarations were held as untyped evidence rows, which meant the
    # goods a taxpayer brought into the country could be attached to a case and
    # never checked: no arithmetic runs on text. Held as data, the same
    # questions asked of every other population can be asked of this one.
    op.create_table(
        "import_declarations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("declaration_number", sa.String(120), nullable=True),
        sa.Column("provisional_number", sa.String(120), nullable=True),
        sa.Column("declaration_date", sa.Date(), nullable=True),
        sa.Column("importer_name", sa.String(255), nullable=True),
        sa.Column("importer_vatin", sa.String(32), nullable=True),
        sa.Column("origin_country", sa.String(120), nullable=True),
        sa.Column("destination_country", sa.String(120), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("hs_code", sa.String(64), nullable=True),
        # Weights keep the precision the file stated. Quantising them to a
        # currency's two places would state something the file did not.
        sa.Column("gross_weight", sa.Numeric(18, 6), nullable=True),
        sa.Column("net_weight", sa.Numeric(18, 6), nullable=True),
        sa.Column("customs_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("customs_duty", sa.Numeric(18, 2), nullable=True),
        sa.Column("import_vat", sa.Numeric(18, 2), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index("ix_import_declarations_dataset_id", "import_declarations", ["dataset_id"])
    op.create_index(
        "ix_import_declarations_declaration_number", "import_declarations", ["declaration_number"]
    )
    op.create_index(
        "ix_import_declarations_provisional_number", "import_declarations", ["provisional_number"]
    )
    op.create_index("ix_import_declarations_declaration_date", "import_declarations", ["declaration_date"])

    # What the file carried that the schema has no field for. The dataset
    # already recorded the opposite - fields the schema expected and the file
    # omitted - and reporting only that direction means a file with three
    # columns nobody reads looks identical to one with none.
    op.add_column(
        "datasets",
        sa.Column(
            "unmapped_columns",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )

    # Import checks are their own category. A declaration is not an invoice,
    # and filing its verdicts under the purchase register would put results
    # about one population under the heading of another.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE rule_category ADD VALUE IF NOT EXISTS 'IMPORTS'")


def downgrade() -> None:
    op.drop_column("datasets", "unmapped_columns")
    op.drop_index("ix_import_declarations_declaration_date", table_name="import_declarations")
    op.drop_index("ix_import_declarations_provisional_number", table_name="import_declarations")
    op.drop_index("ix_import_declarations_declaration_number", table_name="import_declarations")
    op.drop_index("ix_import_declarations_dataset_id", table_name="import_declarations")
    op.drop_table("import_declarations")
    # Postgres cannot drop a value from an enum in use, and rewriting the type
    # would rewrite every rule result. The value is additive and inert once the
    # code that writes it is rolled back.
