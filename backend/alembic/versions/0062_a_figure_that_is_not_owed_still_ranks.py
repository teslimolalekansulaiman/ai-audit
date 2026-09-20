"""An issue with no tax figure sorted last, under a word that was not true.

Issues are listed worst first, and worst is severity then tax at stake. A flag
that reports no VAT impact contributes nothing to that ordering, so it sinks to
the bottom of its own severity band - and the card reads "not calculable".

On the register this came from, that was the zero-VAT issue: SAR 297,062 of
sales carrying no VAT, where nothing in the file says whether they should have.
The engine had already computed what that would attract at the standard rate,
SAR 44,559.41, and put it in a rule metric no card reads. So the largest
unanswered question on the case sat last in its band, labelled not calculable,
beside the arithmetic for it.

It is not calculable as tax owed, and it never will be until an invoice settles
the treatment - that part was right and is unchanged. What was wrong is that a
figure which is calculable under a stated condition had nowhere to go. This
column is where it goes, kept beside vat_impact and never merged into it: one
is owed and the other is a question, and a list that added them would rank a
question above a debt.

Null for every row already stored. The figure is recomputed by the rule that
produced it, so the next round on a case fills it; backfilling from a metric
string would be reading a number back out of prose.

Revision ID: 8c5f2a06d1e7
Revises: 4b91c7d0e2a5
"""

import sqlalchemy as sa
from alembic import op

revision = "8c5f2a06d1e7"
down_revision = "4b91c7d0e2a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("flag_states", sa.Column("conditional_vat", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("flag_states", "conditional_vat")
