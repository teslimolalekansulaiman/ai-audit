"""A conversation with the corpus, kept.

The retrieval console could answer a question about the regulations and could
not take a second one: the corpus is searched with the question and nothing
else, so "what about the exceptions?" searched for exceptions to nothing. The
conversational layer resolves the follow-up before retrieving, which means the
question the corpus was actually asked is no longer the question that was typed.

That is why this table stores both. A wrong answer to the right question and a
right answer to the wrong question look identical in a thread that only kept
what the auditor wrote, and they have different causes and different fixes.

The version is stored for the same reason. With no audit period to bind to,
"the regulations" means whichever text is currently in force - so the same
question asked before and after a reload can have two correct answers, and six
months later nothing recovers which text produced this one except the row.

Not bound to a case. A question about what the law says has no taxpayer in it,
and a case foreign key would put the answer behind a case nobody is working.

Revision ID: e7c2b4a19d08
Revises: d5a81f3c60b7
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID

revision = "e7c2b4a19d08"
down_revision = "d5a81f3c60b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "regulation_chat_messages",
        sa.Column("id", PgUUID(as_uuid=True), primary_key=True),
        # Turn order. created_at cannot give it: both halves of one exchange are
        # written in the same transaction and now() returns the transaction's own
        # time, so the two rows carry an identical timestamp.
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("asked_as", sa.Text(), nullable=False, server_default=""),
        sa.Column("carried", sa.Text(), nullable=False, server_default=""),
        sa.Column("answered", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("citations", JSONB(), nullable=False, server_default="[]"),
        sa.Column("rejected_citations", JSONB(), nullable=False, server_default="[]"),
        sa.Column("stated_versus_inferred", JSONB(), nullable=False, server_default="[]"),
        sa.Column("retrieval_confidence", sa.String(16), nullable=False, server_default="NONE"),
        sa.Column("retrieval_basis", sa.Text(), nullable=False, server_default=""),
        sa.Column("versions", JSONB(), nullable=False, server_default="[]"),
        sa.Column("notes", JSONB(), nullable=False, server_default="[]"),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("actor", sa.String(120), nullable=False, server_default="Auditor"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # The thread is read newest-first and reversed, so the order it is read in is
    # the order it is indexed on.
    op.create_index("ix_regulation_chat_messages_seq", "regulation_chat_messages", ["seq"])


def downgrade() -> None:
    op.drop_index("ix_regulation_chat_messages_seq", table_name="regulation_chat_messages")
    op.drop_table("regulation_chat_messages")
