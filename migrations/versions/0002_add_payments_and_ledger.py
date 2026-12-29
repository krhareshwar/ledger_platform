"""add payments and ledger entries

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(18, 2), nullable=False)


def account_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        ["accounts.id"],
        name=op.f(f"fk_{table}_{column}_accounts"),
        ondelete="RESTRICT",
    )


def set_account_status_check(condition: str) -> None:
    name = op.f("ck_accounts_status_valid")
    op.drop_constraint(name, "accounts", type_="check")
    op.create_check_constraint(name, "accounts", condition)


def upgrade() -> None:
    set_account_status_check("status IN ('active', 'inactive')")

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("from_account_id", sa.Uuid(), nullable=False),
        sa.Column("to_account_id", sa.Uuid(), nullable=False),
        money("amount"),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
        sa.UniqueConstraint(
            "idempotency_key", name=op.f("uq_payments_idempotency_key")
        ),
        account_fk("payments", "from_account_id"),
        account_fk("payments", "to_account_id"),
        sa.CheckConstraint("amount > 0", name=op.f("ck_payments_amount_positive")),
        sa.CheckConstraint(
            "from_account_id <> to_account_id",
            name=op.f("ck_payments_distinct_accounts"),
        ),
        sa.CheckConstraint(
            "currency IN ('INR')", name=op.f("ck_payments_currency_supported")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'completed')",
            name=op.f("ck_payments_status_valid"),
        ),
        sa.CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)",
            name=op.f("ck_payments_completion_consistent"),
        ),
    )
    for column in ("from_account_id", "to_account_id"):
        op.create_index(op.f(f"ix_payments_{column}"), "payments", [column])

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("entry_type", sa.String(6), nullable=False),
        money("amount"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_entries")),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name=op.f("fk_ledger_entries_payment_id_payments"),
            ondelete="RESTRICT",
        ),
        account_fk("ledger_entries", "account_id"),
        sa.UniqueConstraint(
            "payment_id", "entry_type", name="uq_ledger_entries_payment_entry_type"
        ),
        sa.CheckConstraint(
            "entry_type IN ('debit', 'credit')",
            name=op.f("ck_ledger_entries_entry_type_valid"),
        ),
        sa.CheckConstraint(
            "amount > 0", name=op.f("ck_ledger_entries_amount_positive")
        ),
    )
    op.create_index(
        "ix_ledger_entries_account_history",
        "ledger_entries",
        ["account_id", "created_at", "id"],
    )

    # asyncpg runs one statement per execute call.
    op.execute(
        """
        CREATE FUNCTION reject_ledger_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'ledger entries are immutable';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER ledger_entries_immutable
        BEFORE UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION reject_ledger_change()
        """
    )


def downgrade() -> None:
    op.drop_table("ledger_entries")
    op.execute("DROP FUNCTION reject_ledger_change()")
    op.drop_table("payments")
    # Fails on purpose if inactive accounts exist.
    set_account_status_check("status IN ('active')")
