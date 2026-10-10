"""The line behind a finding

A check's exception named the line it was about and stated what it measured on
it, and the screen could show neither well. Three storage reasons:

- The figures were stored as JSONB, which keeps an object's keys sorted by
  length rather than in the order they were written, so a rate check's figures
  came back with the difference before the rates it is the difference of. JSON
  keeps them as the rule wrote them.
- Only a register row could be pointed at. An exception about a bank line, a
  customs declaration or a trial balance account named it only in its
  reference. Each now points at its line, as a register check's points at its
  row.
- The lines had no order: the key is a random UUID, so a table cut at two
  hundred showed whichever two hundred came back. Each keeps its place in the
  rule's own list.

Revision ID: 9e4b2c7d1a60
Revises: 5d1e7a90c3b2
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "9e4b2c7d1a60"
down_revision = "5d1e7a90c3b2"
branch_labels = None
depends_on = None

#: The new pointers: column, the table it points into.
_POINTERS = (
    ("bank_line_id", "bank_lines"),
    ("customs_line_id", "customs_declarations"),
    ("ledger_account_id", "ledger_accounts"),
)


def upgrade() -> None:
    op.alter_column(
        "rule_exceptions",
        "computed",
        type_=sa.JSON(),
        existing_type=postgresql.JSONB(),
        existing_nullable=False,
        postgresql_using="computed::json",
    )
    for column, table in _POINTERS:
        op.add_column("rule_exceptions", sa.Column(column, postgresql.UUID(as_uuid=True), nullable=True))
        op.create_foreign_key(
            f"rule_exceptions_{column}_fkey",
            "rule_exceptions",
            table,
            [column],
            ["id"],
            ondelete="CASCADE",
        )
        op.create_index(f"ix_rule_exceptions_{column}", "rule_exceptions", [column])
    op.add_column("rule_exceptions", sa.Column("position", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("rule_exceptions", "position")
    for column, _table in reversed(_POINTERS):
        op.drop_index(f"ix_rule_exceptions_{column}", table_name="rule_exceptions")
        op.drop_constraint(f"rule_exceptions_{column}_fkey", "rule_exceptions", type_="foreignkey")
        op.drop_column("rule_exceptions", column)
    op.alter_column(
        "rule_exceptions",
        "computed",
        type_=postgresql.JSONB(),
        existing_type=sa.JSON(),
        existing_nullable=False,
        postgresql_using="computed::jsonb",
    )
