"""identical bytes may be both something we sent and something we received

One unique constraint over (case_id, sha256) covered the whole case, in either
direction and whether or not the row was still live. Two ordinary things were
impossible as a result.

A blank schedule the auditor sends to the taxpayer and the same workbook coming
back are one file by checksum and two entirely different facts. An auditor who
had enclosed a register on a recorded email could not then attach that register
as evidence: the upload was refused as "already attached to this case", naming a
file they had never uploaded as evidence at all.

And a superseded document went on blocking its own bytes for ever, so attaching
a corrected file and then restoring the original could not be done.

Two partial unique indexes replace it: identical bytes cannot be on the case
twice in the same direction, among documents that are still live. Partial
indexes rather than widening the key, because OUTBOUND against everything else
is the distinction that matters - putting `pack` in the key would instead permit
the same evidence in two inbound packs.

Revision ID: e5a71c93bd82
Revises: d84c2f1b7e30
Create Date: 2026-09-06 09:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5a71c93bd82"
down_revision: str | None = "d84c2f1b7e30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_case_document_checksum", "case_documents", type_="unique")
    op.create_index(
        "uq_case_document_live_inbound",
        "case_documents",
        ["case_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("superseded_by IS NULL AND pack <> 'OUTBOUND'"),
    )
    op.create_index(
        "uq_case_document_live_outbound",
        "case_documents",
        ["case_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("superseded_by IS NULL AND pack = 'OUTBOUND'"),
    )


def downgrade() -> None:
    # Rows the new indexes permit and the old constraint did not will make this
    # fail, which is the correct outcome: the constraint cannot be restored over
    # data that legitimately breaks it, and silently deleting a document to make
    # room for one would lose evidence.
    op.drop_index("uq_case_document_live_outbound", "case_documents")
    op.drop_index("uq_case_document_live_inbound", "case_documents")
    op.create_unique_constraint("uq_case_document_checksum", "case_documents", ["case_id", "sha256"])
