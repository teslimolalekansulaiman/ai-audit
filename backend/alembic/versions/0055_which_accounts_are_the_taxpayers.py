"""Which bank accounts belong to the taxpayer, and which account a statement is for.

A bank statement carried no account identity, so "a transfer between the
taxpayer's own accounts" rested entirely on the taxpayer's own wording - and in
an audit the taxpayer writes the descriptions. Anyone could drop a deposit out
of the bank-against-sales comparison by typing "internal transfer" beside it,
and it would be excluded with a tidy reason that nobody could check.

With the accounts known, the check becomes set membership: a credit from an
account on the list is an evidenced exclusion; one from an account that is not
is a description claiming internal that nothing supports, which is a question
rather than a quiet exclusion.

Kept at taxpayer level for the same reason the chart of accounts is. A bank
account belongs to the business rather than to a case, and next period's audit
asks the same question about the same accounts.

Revision ID: 8c4e2f7a91b6
Revises: 2f8b5c91d4a7
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "8c4e2f7a91b6"
down_revision = "2f8b5c91d4a7"
branch_labels = None
depends_on = None

#: How the platform came to believe an account is the taxpayer's. Stored rather
#: than assumed, because a statement the case holds and an auditor's word are
#: different evidence for the same fact.
_SOURCES = ("STATEMENT", "AUDITOR", "TAXPAYER")


def upgrade() -> None:
    source = pg.ENUM(*_SOURCES, name="account_source", create_type=False)
    source.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "taxpayer_bank_accounts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "taxpayer_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("taxpayers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reference", sa.String(64), nullable=False),
        sa.Column("normalised", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=False, server_default=""),
        sa.Column("source", source, nullable=False),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("taxpayer_id", "normalised", name="uq_taxpayer_bank_account"),
    )
    op.create_index("ix_taxpayer_bank_accounts_taxpayer_id", "taxpayer_bank_accounts", ["taxpayer_id"])
    op.create_index("ix_taxpayer_bank_accounts_normalised", "taxpayer_bank_accounts", ["normalised"])

    # Nullable, and absent is not "unknown bank": a great many exports do not
    # state the account, and a case whose statements carry none has to say so
    # rather than have one guessed from a header row.
    op.add_column("datasets", sa.Column("account_reference", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("datasets", "account_reference")
    op.drop_index("ix_taxpayer_bank_accounts_normalised", table_name="taxpayer_bank_accounts")
    op.drop_index("ix_taxpayer_bank_accounts_taxpayer_id", table_name="taxpayer_bank_accounts")
    op.drop_table("taxpayer_bank_accounts")
    pg.ENUM(name="account_source").drop(op.get_bind(), checkfirst=True)
