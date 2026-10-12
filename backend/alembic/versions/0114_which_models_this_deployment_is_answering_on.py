"""Which models this deployment is answering on

A deployment can offer more than one set of models - a hosted service, and the
models served beside it on the sidecar - and until now choosing between them
meant a redeploy. The choice lives here so it can be made from the screen.

Append-only on purpose. The latest row is the choice and the rows before it are
how it got there: a finding raised on a model served next to the platform is a
different claim from the same finding raised on a hosted one, and the only way
to tell afterwards which was running is to have written down when it changed.
An UPDATE would make the current state cheaper to read and the history
impossible to reconstruct.

The row holds a name and nothing else. What a name means is in the deployment's
own configuration, so this table can never become the place a model, an endpoint
or a credential is set from - a row that could do that would be configuration
anything able to write to the database could change.

No row is a real state rather than a missing one: it means the deployment's own
configuration, which is where a fresh database, a restored one and a new
environment all start.

Revision ID: 7c3d5e9a1f84
Revises: 9c4e2a7b1d35
"""

import sqlalchemy as sa

from alembic import op

revision = "7c3d5e9a1f84"
down_revision = "9c4e2a7b1d35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_profile_choices",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile", sa.String(length=128), nullable=False),
        sa.Column("chosen_by", sa.String(length=320), nullable=False),
        sa.Column(
            "chosen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    # Every read is "the latest one", and there is no other query against this
    # table. Descending so the index serves that read directly.
    op.create_index(
        "ix_model_profile_choices_chosen_at",
        "model_profile_choices",
        [sa.text("chosen_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_model_profile_choices_chosen_at", table_name="model_profile_choices")
    op.drop_table("model_profile_choices")
