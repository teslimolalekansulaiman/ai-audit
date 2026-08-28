"""bank statements and trial balances as parsed data, and the fields the rules need

Revision ID: e2a94c17b658
Revises: c58f1e2a9d47
Create Date: 2026-08-28 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e2a94c17b658"
down_revision: str | None = "c58f1e2a9d47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- register fields the rule spec needs and the schema did not carry ----
    # Without supply_category there is no way to tell a zero-rated supply from
    # an exempt one, and the two attract different rules. Without vat_rate the
    # rate can only be inferred from the arithmetic, which cannot distinguish a
    # wrong rate from a wrong base.
    op.add_column("register_rows", sa.Column("supply_category", sa.String(length=64), nullable=True))
    op.add_column("register_rows", sa.Column("vat_rate", sa.Numeric(10, 6), nullable=True))
    op.add_column("register_rows", sa.Column("payment_status", sa.String(length=64), nullable=True))
    # Purchases only: whether the input VAT was claimed, how much was not, and
    # where it was posted. REC-INP-002/003 and REC-EXP-002 need all three.
    op.add_column("register_rows", sa.Column("recoverable_flag", sa.Boolean(), nullable=True))
    op.add_column("register_rows", sa.Column("non_recoverable_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("register_rows", sa.Column("gl_account", sa.String(length=64), nullable=True))

    # --- bank statement lines ------------------------------------------------
    op.create_table(
        "bank_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("counterparty_ref", sa.String(length=255), nullable=True),
        sa.Column("deposit_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("withdrawal_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("running_balance", sa.Numeric(18, 2), nullable=True),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_bank_lines_dataset_id"), "bank_lines", ["dataset_id"])
    op.create_index(op.f("ix_bank_lines_transaction_date"), "bank_lines", ["transaction_date"])

    # --- trial balance accounts ---------------------------------------------
    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("gl_account_code", sa.String(length=64), nullable=True),
        sa.Column("account_name", sa.String(length=255), nullable=True),
        sa.Column("account_type", sa.String(length=64), nullable=True),
        sa.Column("opening_debit", sa.Numeric(18, 2), nullable=True),
        sa.Column("opening_credit", sa.Numeric(18, 2), nullable=True),
        sa.Column("period_debit", sa.Numeric(18, 2), nullable=True),
        sa.Column("period_credit", sa.Numeric(18, 2), nullable=True),
        sa.Column("closing_debit", sa.Numeric(18, 2), nullable=True),
        sa.Column("closing_credit", sa.Numeric(18, 2), nullable=True),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ledger_accounts_dataset_id"), "ledger_accounts", ["dataset_id"])
    op.create_index(op.f("ix_ledger_accounts_code"), "ledger_accounts", ["gl_account_code"])

    # Both types already existed as dataset kinds but landed as untyped evidence
    # rows, which is why 26 of the spec's 63 rules could not run against them.


def downgrade() -> None:
    op.drop_index(op.f("ix_ledger_accounts_code"), table_name="ledger_accounts")
    op.drop_index(op.f("ix_ledger_accounts_dataset_id"), table_name="ledger_accounts")
    op.drop_table("ledger_accounts")
    op.drop_index(op.f("ix_bank_lines_transaction_date"), table_name="bank_lines")
    op.drop_index(op.f("ix_bank_lines_dataset_id"), table_name="bank_lines")
    op.drop_table("bank_lines")
    for column in (
        "gl_account",
        "non_recoverable_amount",
        "recoverable_flag",
        "payment_status",
        "vat_rate",
        "supply_category",
    ):
        op.drop_column("register_rows", column)
