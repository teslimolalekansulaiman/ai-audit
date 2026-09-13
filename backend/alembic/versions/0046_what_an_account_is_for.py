"""what an account in the taxpayer's books is for

A trial balance is a list of names and numbers and nothing about the list says
what any of it means. There is no standard chart of accounts: one taxpayer's
`4100 - Sales` is their trading revenue and another's is a clearing account that
nets to nothing. Every reconciliation that reads the books rests on knowing
which is which, and until now nothing on a case could say.

Two tables, because the working state and the remembered decision are different
things. ``case_account_roles`` holds what was proposed for this case's accounts
and what the auditor settled - one row per account code, and a row with no
confirmed role is one nothing analyses on. ``taxpayer_account_roles`` holds what
they confirmed, keyed on the taxpayer rather than on a file layout: a chart of
accounts belongs to the taxpayer, and two firms on the same accounting software
number their revenue differently.

Both carry a fingerprint of the account's name. A code whose account has been
renamed misses it and comes back to be reviewed, which is the case worth being
strict about - an account renamed from `Suspense` to `Other revenue` has almost
certainly changed what it holds, and inheriting the old decision would carry a
confirmation forward onto something nobody confirmed.

The taxonomy is deliberately wider than the checks that need it today. Adding a
role later is cheap; asking a taxpayer's auditor to re-map a chart of accounts
because the vocabulary was cut to the rules of the moment is not.

Revision ID: e8b3f1d47a29
Revises: d7a5c2f1e934
Create Date: 2026-09-13 16:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8b3f1d47a29"
down_revision: str | None = "d7a5c2f1e934"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: In the order an auditor reads a set of accounts. Mirrors
#: ``app.domain.accounts.AccountRole``; the test suite fails if they drift.
_ROLES = (
    "REVENUE_TRADING",
    "REVENUE_OTHER",
    "REVENUE_CONTRA",
    "VAT_OUTPUT",
    "VAT_INPUT",
    "VAT_PAYABLE",
    "VAT_RECEIVABLE",
    "VAT_SUSPENSE",
    "WITHHOLDING_TAX",
    "COST_OF_SALES",
    "EXPENSE_OPERATING",
    "EXPENSE_BLOCKED",
    "DEPRECIATION",
    "RECEIVABLES",
    "PAYABLES",
    "INVENTORY",
    "CASH_AND_BANK",
    "ADVANCES_RECEIVED",
    "ADVANCES_PAID",
    "ACCRUALS",
    "FIXED_ASSETS",
    "ACCUMULATED_DEPRECIATION",
    "WORK_IN_PROGRESS",
    "INTANGIBLE_ASSETS",
    "LOANS_AND_BORROWINGS",
    "RELATED_PARTY",
    "EQUITY_CAPITAL",
    "RETAINED_EARNINGS",
    "CLEARING_SUSPENSE",
    "INTERCOMPANY",
    "UNCLASSIFIED",
)

_SOURCES = ("FILE", "REMEMBERED", "MODEL", "AUDITOR", "NONE")


def upgrade() -> None:
    # Created once, explicitly. The column definitions below then reference the
    # type with create_type=False, because a Column carrying an ENUM emits its
    # own CREATE TYPE and the second one fails on a type that already exists.
    postgresql.ENUM(*_ROLES, name="account_role").create(op.get_bind(), checkfirst=True)
    postgresql.ENUM(*_SOURCES, name="role_source").create(op.get_bind(), checkfirst=True)
    account_role = postgresql.ENUM(*_ROLES, name="account_role", create_type=False)
    role_source = postgresql.ENUM(*_SOURCES, name="role_source", create_type=False)

    op.create_table(
        "case_account_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("account_code", sa.String(64), nullable=False),
        sa.Column("account_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("name_fingerprint", sa.String(32), nullable=False, server_default=""),
        sa.Column("proposed_role", account_role, nullable=True),
        sa.Column("proposed_from", role_source, nullable=False, server_default="NONE"),
        sa.Column("proposed_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("confirmed_role", account_role, nullable=True),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("case_id", "account_code", name="uq_case_account_role"),
    )
    op.create_index("ix_case_account_roles_case_id", "case_account_roles", ["case_id"])

    op.create_table(
        "taxpayer_account_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "taxpayer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("taxpayers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("account_code", sa.String(64), nullable=False),
        sa.Column("account_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("name_fingerprint", sa.String(32), nullable=False, server_default=""),
        sa.Column("role", account_role, nullable=False),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column(
            "confirmed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("times_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("taxpayer_id", "account_code", name="uq_taxpayer_account_role"),
    )
    op.create_index("ix_taxpayer_account_roles_taxpayer_id", "taxpayer_account_roles", ["taxpayer_id"])


def downgrade() -> None:
    op.drop_index("ix_taxpayer_account_roles_taxpayer_id", table_name="taxpayer_account_roles")
    op.drop_table("taxpayer_account_roles")
    op.drop_index("ix_case_account_roles_case_id", table_name="case_account_roles")
    op.drop_table("case_account_roles")
    postgresql.ENUM(name="role_source").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="account_role").drop(op.get_bind(), checkfirst=True)
