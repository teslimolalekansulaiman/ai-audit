"""the case history records what the auditor decided, not only what the engine found

The history answers "how did this case reach that conclusion", asked by
somebody who was not there. It answered it about the engine in detail - every
flag raised, every round run, every recommendation proposed - and barely at all
about the person working the case.

Thirteen actions left no line. An auditor could accept fourteen of fifteen
Critical exceptions with a reason, confirm what a model read out of an email,
change what document a worksheet is, throw away the whole analysis and start
again, and the history would show none of it. On a case that later goes to a
tribunal, the half a reviewer is actually there to check was the half that was
missing.

Nine new kinds, and two that were declared from the start and never once
written: ROUND_STARTED, so a round no longer completes without having begun,
and REQUEST_CLOSED, so a request that ran its course says so.

Nothing is backfilled. An action that recorded no event at the time did not
record one, and inventing lines for it now would be inventing history.

Revision ID: c4e19b830fd7
Revises: b2d84f1a76c3
Create Date: 2026-09-07 09:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4e19b830fd7"
down_revision: str | None = "b2d84f1a76c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: In the order they occur on a case, which is the order they read in.
_ADDED = (
    "SHEET_ASSIGNED",
    "DOCUMENT_REMOVED",
    "MAPPING_CONFIRMED",
    "REQUEST_UPDATED",
    "EXCEPTION_DECIDED",
    "HYPOTHESIS_DECIDED",
    "READING_CONFIRMED",
    "REGULATORY_SWEEP",
    "ANALYSIS_CLEARED",
)


def upgrade() -> None:
    for value in _ADDED:
        op.execute(f"ALTER TYPE event_type ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Postgres cannot drop a value from an enum type in place.

    Rebuilding it would mean rewriting every event that used one of these to a
    kind that no longer exists - which is to say, deleting the history this
    migration was written to record. The values are left; nothing writes them
    once the application is rolled back.
    """
