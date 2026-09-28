"""The provision named the way an auditor refers to it, not only as an identifier.

Every retrieved passage has carried two things since the corpus was built: the
identifier that makes it checkable - ``VAT_IR_ART3_P1_AR_V2025``, which resolves
to that exact text, in that language, in that version - and the reference a
person reads, "VAT Implementing Regulations — Article 3(1)". The conversation
stored the first and dropped the second, so the answer named the article in its
sentence and the line underneath it, the one that exists to let somebody go and
check, showed a string to decode.

Stored rather than resolved when the thread is read, for the reason the version
is stored: the corpus moves. An instrument gets reloaded, a version superseded,
an article renumbered by an amendment - and a reference looked up later would
describe a passage this answer never saw.

Revision ID: f4b8d6e2a913
Revises: e7c2b4a19d08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f4b8d6e2a913"
down_revision = "e7c2b4a19d08"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "regulation_chat_messages",
        sa.Column("cited", JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("regulation_chat_messages", "cited")
