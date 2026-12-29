"""One customer account per user, with a permanent identity."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ImmutableAccountFieldError
from app.domain.money import SYSTEM_ACCOUNT_ID
from app.models import Account, User

pytestmark = pytest.mark.asyncio
URL = "/api/v1/accounts"
ADMIN = "/api/v1/admin/accounts"
BODY = {"owner_name": "Arun", "currency": "INR"}
CHANGES = {
    "id": uuid.uuid4(),
    "owner_user_id": uuid.uuid4(),
    "owner_name": "Someone else",
    "created_at": datetime(2000, 1, 1, tzinfo=UTC),
    "kind": "system",
    "currency": "USD",
}


def assert_already_exists(response) -> None:
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "ACCOUNT_ALREADY_EXISTS"
    assert error["message"] == "This user already has an account."


async def test_second_account_is_rejected(client, db, alice) -> None:
    first = await client.post(URL, json=BODY)
    assert first.status_code == 201
    assert first.json()["owner_user_id"] == str(alice.id)
    assert_already_exists(await client.post(URL, json=BODY))
    assert await db.count(Account) == 1


async def test_each_user_gets_one_with_the_same_name(client, db, make_user) -> None:
    bob = await make_user()
    assert (await client.post(URL, json=BODY)).status_code == 201
    second = await client.post(URL, json=BODY, headers=bob.headers)
    assert second.status_code == 201
    assert await db.count(Account) == 2


async def test_concurrent_creation_makes_one_account(client, db, alice) -> None:
    # Holding the user row guarantees that the requests really overlap.
    responses = await db.run_while_locked(
        [alice.id],
        *(client.post(URL, json=BODY) for _ in range(5)),
        model=User,
    )
    assert sorted(r.status_code for r in responses) == [201, 409, 409, 409, 409]
    assert await db.count(Account) == 1


async def test_inactive_account_still_counts(client, db) -> None:
    await db.add_account(status="inactive")
    assert_already_exists(await client.post(URL, json=BODY))


@pytest.mark.parametrize("owner", ["existing", "missing"])
async def test_database_enforces_ownership(client, db, alice, owner) -> None:
    await db.add_account()  # alice's account
    account = Account(
        owner_name="Extra",
        owner_user_id=alice.id if owner == "existing" else None,
    )
    with pytest.raises(IntegrityError):
        async with db.sessions.begin() as session:
            session.add(account)


@pytest.mark.parametrize("field", CHANGES)
async def test_database_rejects_identity_changes(client, db, field) -> None:
    account_id = await db.add_account()
    value = CHANGES[field]
    if field == "owner_user_id":
        value = await db.add_user()  # a real user, so only the trigger objects
    with pytest.raises(IntegrityError, match="immutable"):
        async with db.sessions.begin() as session:
            # A bulk update skips the application check on purpose.
            await session.execute(
                update(Account)
                .where(Account.id == account_id)
                .values({field: value})
            )


@pytest.mark.parametrize("field", CHANGES)
async def test_application_rejects_identity_changes(client, db, field) -> None:
    account_id = await db.add_account()
    async with db.sessions() as session:
        account = await session.get(Account, account_id)
        with pytest.raises(ImmutableAccountFieldError):
            setattr(account, field, CHANGES[field])


async def test_database_rejects_deletion(client, db) -> None:
    account_id = await db.add_account()
    with pytest.raises(IntegrityError, match="cannot be deleted"):
        async with db.sessions.begin() as session:
            await session.execute(delete(Account).where(Account.id == account_id))


@pytest.mark.parametrize("field", [*CHANGES, "balance"])
async def test_admin_request_cannot_change_fields(client, db, alice, field) -> None:
    await db.set_role(alice.id, "admin")
    account_id = await db.add_account()
    before = (await client.get(f"{URL}/{account_id}")).json()

    response = await client.patch(
        f"{ADMIN}/{account_id}/status",
        json={"status": "inactive", field: "changed"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IMMUTABLE_FIELD"
    assert (await client.get(f"{URL}/{account_id}")).json() == before


async def test_system_account_keeps_funding(client, db, alice, new_key) -> None:
    await db.set_role(alice.id, "admin")
    accounts = [await db.add_account(), await db.add_account()]
    for account_id in accounts:
        response = await client.post(
            f"{ADMIN}/{account_id}/fund",
            json={"amount": "10.00", "currency": "INR"},
            headers={"Idempotency-Key": await new_key()},
        )
        assert response.status_code == 201
    assert await db.balance(SYSTEM_ACCOUNT_ID) == Decimal("-20.00")
