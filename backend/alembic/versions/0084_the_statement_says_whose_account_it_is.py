"""What a statement's own header said about whose account it is.

Rule 22 takes inter-account transfers out of the comparison against declared
sales. A deposit described as ``تحويل داخلي`` - an internal transfer - naming a
sender ``ABC`` is only out of it if ABC is the taxpayer, and
:mod:`app.investigation.ownership` has always refused to take the word for it.
What it had nothing to check against was the other side: who the account
belongs to.

The statement says so, in its own header, and nothing read it. The parser scored
its way to the header row of the table and started there; the block above it -
the bank, the account number, the holder - was read past as decoration.
:mod:`app.investigation.taxpayer_names` had already written down what that cost:

    A bank statement's account holder would be the strongest source of all,
    and it is absent: nothing parses one.

So every deposit of this shape sat in the honest third state - claimed,
unestablished, left for an auditor to settle by hand. On a real quarter that was
SAR 368.5m of 389.5m, and the statement it arrived on names its holder on the
third line.

Three columns: the holder, the bank, and the labelled pairs above the table that
no alias recognised. The last is the point of the other two - a header written
in words nobody listed has to be a visible gap rather than a silent one, because
a statement this platform cannot read otherwise produces exactly the screen a
statement it read produces.

The account number the header also states needs no column: ``account_reference``
already means it and never had a writer.

Revision ID: d7b2e4a91c63
Revises: c4f1a8d73b19
"""

import sqlalchemy as sa
from alembic import op

revision = "d7b2e4a91c63"
down_revision = "c4f1a8d73b19"
branch_labels = None
depends_on = None

_TABLE = "datasets"

#: Name, type and default, written once. The lengths are the model's.
#:
#: The account the header states is not among them. ``datasets`` already has a
#: column meaning exactly that - ``account_reference`` - and it had no writer at
#: all, so the path from a statement to the taxpayer's established accounts read
#: a field nothing ever filled. A second column for the same fact would be two
#: answers to one question.
_COLUMNS: tuple[tuple[str, sa.types.TypeEngine, str], ...] = (
    ("statement_holder", sa.String(255), "''"),
    ("statement_bank", sa.String(255), "''"),
)


#: The source a name established this way carries.
#:
#: Declared for a long time only as a comment saying why there was no value:
#: nothing parsed a holder, and a member nobody can produce reads on a screen as
#: evidence the platform holds and does not. There is one now.
_SOURCE = ("alias_source", "STATEMENT")


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        op.execute(f"ALTER TYPE {_SOURCE[0]} ADD VALUE IF NOT EXISTS '{_SOURCE[1]}'")

    for name, kind, default in _COLUMNS:
        op.add_column(
            _TABLE,
            sa.Column(name, kind, nullable=False, server_default=sa.text(default)),
        )
    op.add_column(
        _TABLE,
        sa.Column(
            "preamble_unread",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    # The enum value stays. Postgres cannot drop one, and a row already written
    # with it would be unreadable if it could.
    op.drop_column(_TABLE, "preamble_unread")
    for name, _, _ in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
