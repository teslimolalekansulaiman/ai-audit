"""An item on a request to the taxpayer can be a question.

Everything the auditor could ask for was a document, because the only thing
that created a request item was the evidence plan and the evidence plan works
from document kinds. So an issue whose answer is an explanation - what the Q3
transfer was for, why the register stops for six weeks - had nowhere to be
asked. The auditor asked it in the letter by hand, and nothing on the case knew
it had been asked or noticed when it was not answered.

Two shapes now, on one request and in one letter, because a taxpayer receiving
two letters for one review is the thing the consolidation pass exists to
prevent. They are told apart because what closes them differs: a document ask is
closed by a file arriving and reading as the kind asked for, and an information
ask is closed by the taxpayer's own words.

Revision ID: 7a3d18ecb640
Revises: 4b7e91c0d523
"""

import sqlalchemy as sa
from alembic import op

revision = "7a3d18ecb640"
down_revision = "4b7e91c0d523"
branch_labels = None
depends_on = None

_ASK_KIND = sa.Enum("DOCUMENT", "INFORMATION", name="ask_kind")


def upgrade() -> None:
    _ASK_KIND.create(op.get_bind(), checkfirst=True)
    # Every item that already exists asked for a document, because until now
    # nothing else could be asked for. The default states that rather than
    # leaving the column to be inferred from a null.
    op.add_column(
        "request_items",
        sa.Column("ask_kind", _ASK_KIND, nullable=False, server_default="DOCUMENT"),
    )
    # A question names no document kind. Inventing one so the column could stay
    # non-nullable would put a file into the matching pass that nobody asked the
    # taxpayer for, and leave it outstanding for as long as the case ran.
    op.alter_column(
        "request_items", "document_kind", existing_type=sa.Enum(name="document_kind"), nullable=True
    )


def downgrade() -> None:
    """Information items are removed before the column that identifies them.

    They cannot be carried back: the old shape has no way to express a question,
    and giving each one a document kind to fit would turn every explanation the
    auditor asked for into a file they did not.
    """
    op.execute("DELETE FROM request_items WHERE ask_kind = 'INFORMATION'")
    op.execute("UPDATE request_items SET document_kind = 'OTHER' WHERE document_kind IS NULL")
    op.alter_column(
        "request_items", "document_kind", existing_type=sa.Enum(name="document_kind"), nullable=False
    )
    op.drop_column("request_items", "ask_kind")
    _ASK_KIND.drop(op.get_bind(), checkfirst=True)
