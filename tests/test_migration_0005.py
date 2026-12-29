"""Migration 0005 must stop on bad data and leave it untouched."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from app.models import Account
from tests.conftest import alembic_config

pytestmark = pytest.mark.asyncio


async def migrate(direction, revision: str) -> None:
    # Alembic starts its own event loop, so it runs in a separate thread.
    await asyncio.to_thread(direction, alembic_config(), revision)


async def add_legacy_accounts(db, *owners) -> list:
    accounts = [Account(owner_name="Legacy", owner_user_id=o) for o in owners]
    async with db.sessions.begin() as session:
        session.add_all(accounts)
    return [account.id for account in accounts]


async def empty_accounts(db) -> None:
    async with db.engine.begin() as connection:
        await connection.execute(text("TRUNCATE accounts CASCADE"))


async def test_stops_on_duplicates_then_on_unowned(
    anonymous, db, make_user
) -> None:
    admin, owner = await make_user(), await make_user()
    await db.set_role(admin.id, "admin")
    await migrate(command.downgrade, "0004")
    try:
        await add_legacy_accounts(db, owner.id, owner.id)
        with pytest.raises(RuntimeError, match="more than one customer account"):
            await migrate(command.upgrade, "head")
        assert await db.count(Account) == 2  # nothing was deleted

        await empty_accounts(db)
        first, second = await add_legacy_accounts(db, None, None)
        with pytest.raises(RuntimeError, match="no owner"):
            await migrate(command.upgrade, "head")

        # The admin endpoint assigns legacy owners before the upgrade.
        body = {"user_id": str(owner.id)}
        url = "/api/v1/admin/accounts/{}/owner"
        assigned = await anonymous.post(
            url.format(first), json=body, headers=admin.headers
        )
        assert assigned.status_code == 200
        again = await anonymous.post(
            url.format(second), json=body, headers=admin.headers
        )
        assert again.json()["error"]["code"] == "ACCOUNT_ALREADY_EXISTS"

        body = {"user_id": str(admin.id)}
        response = await anonymous.post(
            url.format(second), json=body, headers=admin.headers
        )
        assert response.status_code == 200
        await migrate(command.upgrade, "head")
    finally:
        await empty_accounts(db)
        await migrate(command.upgrade, "head")
