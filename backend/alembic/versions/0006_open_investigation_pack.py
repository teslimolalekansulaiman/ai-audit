"""an open investigation pack: any workbook, any sheet, several per kind

Revision ID: c4e1b7d92f30
Revises: 85ad914f75c8
Create Date: 2026-08-26 00:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4e1b7d92f30"
down_revision: str | None = "85ad914f75c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A worksheet, and what it is taken to be. The pack's unit is the sheet
    # rather than the file, so one workbook can carry the return and both
    # registers and a year of trading can arrive as twelve files.
    op.create_table(
        "pack_sheets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("sheet_name", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "document_kind",
            postgresql.ENUM(name="document_kind", create_type=False),
            nullable=True,
        ),
        sa.Column(
            "detected_kind",
            postgresql.ENUM(name="document_kind", create_type=False),
            nullable=True,
        ),
        sa.Column("detection_confidence", sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column("detection_reason", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "alternatives",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "assigned_by",
            postgresql.ENUM(name="classified_by", create_type=False),
            server_default="SYSTEM_PROPOSED",
            nullable=False,
        ),
        sa.Column("included", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("data_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["case_documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "sheet_name", name="uq_pack_sheet"),
    )
    op.create_index(op.f("ix_pack_sheets_case_id"), "pack_sheets", ["case_id"])
    op.create_index(op.f("ix_pack_sheets_document_id"), "pack_sheets", ["document_id"])
    op.create_index(op.f("ix_pack_sheets_document_kind"), "pack_sheets", ["document_kind"])

    # A dataset can now span several worksheets, so it records which ones. A
    # snapshot rather than a foreign key: a round pins a dataset version and
    # must still be able to say what it analysed after a file is detached.
    op.add_column(
        "datasets",
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )

    # Existing datasets each came from exactly one document and one sheet.
    op.execute(
        """
        UPDATE datasets AS d
           SET sources = jsonb_build_array(
                   jsonb_build_object(
                       'document_id', d.document_id::text,
                       'filename', c.filename,
                       'sheet_name', d.sheet_name,
                       'rows', d.row_count
                   )
               )
          FROM case_documents AS c
         WHERE c.id = d.document_id
        """
    )

    # And each of those documents contributed one sheet, already confirmed by
    # whoever attached it, so earlier cases keep working unchanged.
    op.execute(
        """
        INSERT INTO pack_sheets (
            id, case_id, document_id, sheet_name, position, document_kind,
            detected_kind, detection_confidence, detection_reason, alternatives,
            assigned_by, included, data_rows, created_at
        )
        SELECT gen_random_uuid(), d.case_id, d.document_id, d.sheet_name, 0, c.document_kind,
               c.document_kind, NULL, 'Attached before sheets were classified.', '[]'::jsonb,
               'AUDITOR_CONFIRMED', TRUE, d.row_count, c.uploaded_at
          FROM datasets AS d
          JOIN case_documents AS c ON c.id = d.document_id
         WHERE d.is_current
           AND c.superseded_by IS NULL
           AND d.sheet_name <> ''
        ON CONFLICT (document_id, sheet_name) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_column("datasets", "sources")
    op.drop_index(op.f("ix_pack_sheets_document_kind"), table_name="pack_sheets")
    op.drop_index(op.f("ix_pack_sheets_document_id"), table_name="pack_sheets")
    op.drop_index(op.f("ix_pack_sheets_case_id"), table_name="pack_sheets")
    op.drop_table("pack_sheets")
