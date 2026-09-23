"""Which limb it engaged, and who the other party is

A reading said whether a line engaged its criteria and, where it did not, which
declared exclusion took it out. Two things were missing on the other side of
that answer.

Which limb. Article 50 blocks seven kinds of expenditure and states a different
exception against several of them, so "engages Article 50" is a population no
auditor can work: the argument that rescues a catering line is a statutory
obligation to feed staff at the workplace, and the one that rescues a motor
policy is that the vehicle carries eleven people. One heading over both hides
which question each row is asking.

Who the other party is. The account reference a reading copies answers the
ownership question only when the narrative names an account. "Transfer to ABC
Trading Co." names none, so nothing could check it - and the deposit left the
comparison against declared sales on the strength of the word "transfer", which
is the taxpayer's own word about the taxpayer's own money.

Both are empty on every reading already stored, which is true: they were read
against a question that did not ask. They fill as wordings are read again.

Revision ID: 4c6b1f90a2d7
Revises: 9a24e7c1b3f8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4c6b1f90a2d7"
down_revision: str | None = "9a24e7c1b3f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "receipt_readings",
        sa.Column("engaged_under", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "receipt_readings",
        sa.Column("counterparty_name", sa.String(length=255), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("receipt_readings", "counterparty_name")
    op.drop_column("receipt_readings", "engaged_under")
