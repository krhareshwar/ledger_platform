"""add account ownership, funding and the idempotency key registry

Revision ID: 0004
Revises: 0003

Existing accounts keep owner_user_id NULL (an admin assigns them later). Existing
payments keep their keys; those keys are not in the registry, so they are rejected
if sent again and can never execute a second time.
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

SYSTEM_ACCOUNT_ID = "00000000-0000-0000-0000-000000000001"


def user_fk(table: str, column: str) -> None:
    op.create_foreign_key(
        op.f(f"fk_{table}_{column}_users"),
        table,
        "users",
        [column],
        ["id"],
        ondelete="RESTRICT",
    )


def set_balance_check(condition: str) -> None:
    name = op.f("ck_accounts_balance_non_negative")
    op.drop_constraint(name, "accounts", type_="check")
    op.create_check_constraint(name, "accounts", condition)


def upgrade() -> None:
    op.add_column("accounts", sa.Column("owner_user_id", sa.Uuid(), nullable=True))
    op.add_column(
        "accounts",
        sa.Column("kind", sa.String(10), server_default="customer", nullable=False),
    )
    user_fk("accounts", "owner_user_id")
    op.create_check_constraint(
        op.f("ck_accounts_kind_valid"), "accounts", "kind IN ('customer', 'system')"
    )
    set_balance_check("kind = 'system' OR balance >= 0")
    op.create_index(
        "ix_accounts_owner_created", "accounts", ["owner_user_id", "created_at"]
    )
    op.execute(
        "INSERT INTO accounts (id, owner_name, kind) "
        f"VALUES ('{SYSTEM_ACCOUNT_ID}', 'System funding', 'system')"
    )

    op.add_column(
        "payments",
        sa.Column("kind", sa.String(10), server_default="transfer", nullable=False),
    )
    op.add_column(
        "payments", sa.Column("initiated_by_user_id", sa.Uuid(), nullable=True)
    )
    user_fk("payments", "initiated_by_user_id")
    op.create_check_constraint(
        op.f("ck_payments_kind_valid"), "payments", "kind IN ('transfer', 'funding')"
    )

    op.create_table(
        "idempotency_keys",
        sa.Column("key", sa.String(36), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_idempotency_keys")),
        sa.UniqueConstraint(
            "payment_id", name=op.f("uq_idempotency_keys_payment_id")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_idempotency_keys_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name=op.f("fk_idempotency_keys_payment_id_payments"),
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        op.f("ix_idempotency_keys_user_id"), "idempotency_keys", ["user_id"]
    )
    op.create_index(
        "ix_idempotency_keys_unused_expiry",
        "idempotency_keys",
        ["expires_at"],
        postgresql_where=sa.text("payment_id IS NULL"),
    )

    op.execute(
        """
        CREATE FUNCTION reject_completed_payment_change() RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'completed' THEN
                RAISE EXCEPTION 'completed payments are immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER payments_completed_immutable
        BEFORE UPDATE OR DELETE ON payments
        FOR EACH ROW EXECUTE FUNCTION reject_completed_payment_change()
        """
    )


def downgrade() -> None:
    query = sa.text(
        "SELECT EXISTS (SELECT 1 FROM idempotency_keys) "
        "OR EXISTS (SELECT 1 FROM accounts WHERE owner_user_id IS NOT NULL)"
    )
    if op.get_bind().execute(query).scalar():
        raise RuntimeError("Refusing to downgrade: keys or ownership would be lost")

    op.execute("DROP TRIGGER payments_completed_immutable ON payments")
    op.execute("DROP FUNCTION reject_completed_payment_change()")
    op.drop_table("idempotency_keys")

    op.drop_constraint(op.f("ck_payments_kind_valid"), "payments", type_="check")
    op.drop_constraint(
        op.f("fk_payments_initiated_by_user_id_users"),
        "payments",
        type_="foreignkey",
    )
    op.drop_column("payments", "initiated_by_user_id")
    op.drop_column("payments", "kind")

    # Funding requires a key, so none can exist once the registry is empty.
    op.execute(f"DELETE FROM accounts WHERE id = '{SYSTEM_ACCOUNT_ID}'")
    op.drop_index("ix_accounts_owner_created", table_name="accounts")
    set_balance_check("balance >= 0")
    op.drop_constraint(op.f("ck_accounts_kind_valid"), "accounts", type_="check")
    op.drop_constraint(
        op.f("fk_accounts_owner_user_id_users"), "accounts", type_="foreignkey"
    )
    op.drop_column("accounts", "kind")
    op.drop_column("accounts", "owner_user_id")
