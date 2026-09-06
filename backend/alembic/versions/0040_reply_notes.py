"""what else the taxpayer said, beside what was asked

A taxpayer answering a document request routinely says something in passing that
no request asked about and an auditor would want to know: the accounting system
changed mid-period, a branch was sold, a fire took the 2024 records, the person
who filed the returns has left. None of it maps to an ask, so the reply reader -
which matches a reply against the list of things requested - dropped all of it.

Kept in their own columns rather than mixed into the items, because they answer
a different question. An item says what the reply does about something we asked
for; a note says something we did not think to ask about. Reading one as the
other would let a passing remark settle a document request.

Both stand behind the same auditor gate as the items: proposed by the model,
confirmed by a person, and the confirmed list is the only one anything reads.

Revision ID: d84c2f1b7e30
Revises: c3b71e4d92aa
Create Date: 2026-09-06 08:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d84c2f1b7e30"
down_revision: str | None = "c3b71e4d92aa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "correspondence_reply_readings",
        sa.Column(
            "proposed_notes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    # Null, not an empty list: a reading confirmed before this column existed
    # had no notes put to the auditor, which is a different fact from an auditor
    # having looked at some and kept none.
    op.add_column(
        "correspondence_reply_readings",
        sa.Column("confirmed_notes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("correspondence_reply_readings", "confirmed_notes")
    op.drop_column("correspondence_reply_readings", "proposed_notes")
