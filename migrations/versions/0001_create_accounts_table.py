"""create accounts table

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.func.gen_random_uuid(), nullable=False
        ),
        sa.Column("owner_name", sa.String(length=100), nullable=False),
        sa.Column(
            "balance", sa.Numeric(18, 2), server_default=sa.text("0.00"), nullable=False
        ),
        sa.Column(
            "currency", sa.String(length=3), server_default="INR", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=20), server_default="active", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_accounts"),
        sa.CheckConstraint(
            "balance >= 0", name=op.f("ck_accounts_balance_non_negative")
        ),
        sa.CheckConstraint(
            "currency IN ('INR')", name=op.f("ck_accounts_currency_supported")
        ),
        sa.CheckConstraint(
            "status IN ('active')", name=op.f("ck_accounts_status_valid")
        ),
        sa.CheckConstraint(
            r"owner_name ~ '\S'", name=op.f("ck_accounts_owner_name_not_blank")
        ),
    )


def downgrade() -> None:
    op.drop_table("accounts")
