"""index payments by creation time

Revision ID: 0006
Revises: 0005

Without it, the admin payment list sorts the whole table. Built CONCURRENTLY so
payments keep working while it runs.
"""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # CONCURRENTLY cannot run inside a transaction.
    with op.get_context().autocommit_block():
        # A failed concurrent build leaves an invalid index behind.
        op.drop_index(
            "ix_payments_created",
            table_name="payments",
            if_exists=True,
            postgresql_concurrently=True,
        )
        op.create_index(
            "ix_payments_created",
            "payments",
            ["created_at", "id"],
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_payments_created",
            table_name="payments",
            postgresql_concurrently=True,
        )
