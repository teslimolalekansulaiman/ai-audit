"""The books are a third population the Article 50 question can be put to.

The rule about gifts and samples is not arithmetic. It asks whether the
accounts contain them, and the answer is in the account names: a chart with
"gifts to customers" or "عينات مجانية" in it has said something about the
nature of what is in that account, and no reconciliation will ever find it.

What that needs is not a new screen. The question - what was this money for -
is the one already put to the purchase register and to the customs
declarations, and the pipeline that asks it takes its rows as a parameter. So
the books become a third population under the same question, and a wording
appearing in two of them is read once.

Two enum values follow from that. A grouped row now says which of three tables
it lives in rather than two, because a row id alone is ambiguous across them
and an exclusion recorded against the wrong table would silently take somebody
else's row out of a different question's group.

Revision ID: a7c05e3f9d42
Revises: f2a6d90c51b8
"""

from alembic import op

revision = "a7c05e3f9d42"
down_revision = "f2a6d90c51b8"
branch_labels = None
depends_on = None

#: Named rather than written inline, because the test that compares the
#: database's vocabulary with the code's reads this.
_VALUES: tuple[tuple[str, str], ...] = (("reading_source", "LEDGER_ACCOUNT"),)


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, which risks the stored overrides to
    undo something that costs nothing left in place: a value no row carries is
    inert.
    """
