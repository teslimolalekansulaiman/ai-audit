"""What a check rested on that nobody had settled, stored beside what it found.

A round may now be told to proceed on readings an auditor has not agreed, which
is better than the alternative - every check that depends on one declining, so a
case where nobody has worked through sixty-seven Arabic purchase descriptions
produces no findings at all - and worse than nothing if the findings then read
like findings on settled facts. ``VAT-MATH-011`` computes blocked input VAT and
is in the one rule family that reaches CRITICAL. The arithmetic is arithmetic;
the population it computed over was chosen by a model's reading of what each
description meant, and a Critical refusing sign-off is a claim about a
population somebody agreed.

So the engines record what each check read that nobody had settled, and it is
stored here rather than re-derived on the next page load. That is the difference
from ``qualified_by``, which sits beside it on the same table: a limitation is a
property of the file and is still there whenever anybody looks, while what a
check rested on is a fact about one run of it. An auditor who settles the
readings afterwards has not changed what the round did, and a screen that
recomputed this would quietly rewrite the round's own record of itself.

Two tables, because the two surfaces that carry a figure both read it: the rule
results, and the reconciliations - a books comparison reads the chart by the
role an auditor confirmed, and on a round running this way those roles are a
model's proposals.

Revision ID: c4f1a8d73b19
Revises: b93e4c6f2a05
"""

import sqlalchemy as sa
from alembic import op

revision = "c4f1a8d73b19"
down_revision = "b93e4c6f2a05"
branch_labels = None
depends_on = None

#: Named rather than written twice, because both columns hold the same thing in
#: the same shape and a schema where they differ would be a bug nobody could see.
_TABLES: tuple[str, ...] = ("rule_results", "reconciliations")

_COLUMN = "rested_on"


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                _COLUMN,
                sa.dialects.postgresql.JSONB(),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, _COLUMN)
