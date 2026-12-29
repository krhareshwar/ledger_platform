"""one customer account per user, with immutable identity

Revision ID: 0005
Revises: 0004

Changes no rows. If existing data breaks a rule, the migration stops and lists it.
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

MAX_LISTED = 20
PROBLEMS = {
    "Users with more than one customer account (user id)": """
        SELECT owner_user_id FROM accounts
        WHERE kind = 'customer' AND owner_user_id IS NOT NULL
        GROUP BY owner_user_id HAVING count(*) > 1
    """,
    "Customer accounts with no owner (account id)": """
        SELECT id FROM accounts
        WHERE kind = 'customer' AND owner_user_id IS NULL
    """,
    "System accounts that have an owner (account id)": """
        SELECT id FROM accounts
        WHERE kind = 'system' AND owner_user_id IS NOT NULL
    """,
}


def check_existing_data() -> None:
    connection = op.get_bind()
    report = []
    for title, query in PROBLEMS.items():
        ids = [str(row[0]) for row in connection.execute(sa.text(query))]
        if ids:
            shown = ", ".join(ids[:MAX_LISTED])
            report.append(f"- {title}: {len(ids)} found: {shown}")
    if report:
        raise RuntimeError(
            "Migration 0005 stopped. Nothing was changed by it.\n"
            + "\n".join(report)
            + "\nSee docs/ONE_ACCOUNT.md for how to resolve this."
        )


def upgrade() -> None:
    # Block writes so data cannot change between the check and the constraints.
    op.execute("LOCK TABLE accounts IN SHARE ROW EXCLUSIVE MODE")
    check_existing_data()

    op.create_check_constraint(
        op.f("ck_accounts_owner_matches_kind"),
        "accounts",
        "(kind = 'customer' AND owner_user_id IS NOT NULL) "
        "OR (kind = 'system' AND owner_user_id IS NULL)",
    )
    op.create_index(
        "uq_accounts_one_customer_per_owner",
        "accounts",
        ["owner_user_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'customer'"),
    )
    # Deleting is blocked too: delete-and-recreate would bypass immutability.
    op.execute(
        """
        CREATE FUNCTION protect_account_identity() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'accounts cannot be deleted'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF ROW(NEW.id, NEW.owner_user_id, NEW.owner_name,
                   NEW.created_at, NEW.kind, NEW.currency)
               IS DISTINCT FROM
               ROW(OLD.id, OLD.owner_user_id, OLD.owner_name,
                   OLD.created_at, OLD.kind, OLD.currency) THEN
                RAISE EXCEPTION 'account identity fields are immutable'
                    USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER accounts_identity_protected
        BEFORE UPDATE OR DELETE ON accounts
        FOR EACH ROW EXECUTE FUNCTION protect_account_identity()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER accounts_identity_protected ON accounts")
    op.execute("DROP FUNCTION protect_account_identity()")
    op.drop_index("uq_accounts_one_customer_per_owner", table_name="accounts")
    op.drop_constraint(
        op.f("ck_accounts_owner_matches_kind"), "accounts", type_="check"
    )
