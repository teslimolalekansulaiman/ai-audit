"""A reading only an auditor could give.

Every question the platform asks of a file's wordings - is this purchase
restricted, is this deposit a customer receipt - was answered by a model and
then agreed or corrected by the auditor. Where no model reading existed the
auditor could do neither: the route answered "no reading for that wording", and
with no model configured, or a call that failed, the car on a construction
company's purchase register and every deposit on its bank statement stayed
unanswerable by anybody.

The auditor's answer is now recorded as a reading of its own, and the reading
says who gave it first. The account roles have carried that since they were
written; the wordings had nowhere to put it. Every reading already stored was
written by a model, which is what the default records.

Revision ID: d854181337b0
Revises: 9e39f291c112
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d854181337b0"
down_revision = "9e39f291c112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    role_source = postgresql.ENUM(name="role_source", create_type=False)
    op.add_column(
        "receipt_readings",
        sa.Column("proposed_from", role_source, nullable=False, server_default="MODEL"),
    )


def downgrade() -> None:
    op.drop_column("receipt_readings", "proposed_from")
