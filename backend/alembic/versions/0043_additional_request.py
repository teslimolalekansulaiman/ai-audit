"""asking for something new is not the same letter as chasing something old

A case asks the taxpayer for documents twice, and the two asks are different
letters. The opening request says what the audit needs to begin. A later one
asks for what the analysis turned out to need - a bank statement for the quarter
the unexplained credit sits in, the contract behind a zero-rated supply - which
nobody had a reason to ask for until the round ran.

Both arrived under the same heading, because the kind was decided by counting
the letters that had gone before: first one is a request, everything after is a
follow-up. That answers "is this the first?" and nothing else, so a chase for a
register that never arrived and a fresh ask for a document nobody had mentioned
were filed as the same thing, and the sent list could not tell an auditor - or
the taxpayer, or anyone reading the case afterwards - which of them had been
sent.

The kind is now decided by what produced the letter rather than by how many came
before it. That also settles an ordering bug: a completeness chase drafted
before the first request letter used to make that first letter, the opening ask
of the whole audit, arrive labelled a follow-up.

Nothing is backfilled. A letter already on a case was composed under the old
rule and went to the taxpayer under whatever heading it carried; relabelling it
now would rewrite what was sent to say what we would say today.

Revision ID: b2d84f1a76c3
Revises: f1c39a7e5b64
Create Date: 2026-09-06 16:20:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b2d84f1a76c3"
down_revision: str | None = "f1c39a7e5b64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE correspondence_type ADD VALUE IF NOT EXISTS 'ADDITIONAL_REQUEST'")


def downgrade() -> None:
    """Postgres cannot drop a value from an enum type in place.

    Rebuilding the type would mean rewriting every correspondence row to a kind
    that no longer exists, which is a lossier operation than leaving an unused
    value in the type. The value is left; nothing reads it once the application
    is rolled back.
    """
