import uuid

import pytest

from app.models import Account

pytestmark = pytest.mark.asyncio
URL = "/api/v1/accounts"
VALID = {"owner_name": "Arun", "currency": "INR"}


async def test_create_and_retrieve(client, db) -> None:
    created = await client.post(URL, json=VALID)
    body = created.json()
    assert created.status_code == 201
    assert body["balance"] == "0.00"
    assert body["status"] == "active"
    assert (await db.balance(uuid.UUID(body["id"]))) == 0

    fetched = await client.get(f"{URL}/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == body


@pytest.mark.parametrize(
    "overrides",
    [
        {"owner_name": ""},
        {"owner_name": "   "},
        {"owner_name": "a" * 101},
        {"owner_name": "a\x00b"},
        {"currency": "USD"},
        {"balance": "100.00"},
        {"status": "inactive"},
        {"id": str(uuid.uuid4())},
        {"created_at": "2020-01-01T00:00:00Z"},
    ],
)
async def test_invalid_account_is_not_stored(client, db, overrides) -> None:
    response = await client.post(URL, json={**VALID, **overrides})
    assert response.status_code == 422
    assert await db.count(Account) == 0


async def test_unknown_and_invalid_id(client) -> None:
    missing = await client.get(f"{URL}/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"
    assert (await client.get(f"{URL}/nope")).status_code == 422


async def test_pagination(client, db, alice) -> None:
    # Only an admin can see more than one account.
    await db.set_role(alice.id, "admin")
    ids = {str(await db.add_account()) for _ in range(3)}
    first = (await client.get(URL, params={"limit": 2})).json()
    second = (await client.get(URL, params={"limit": 2, "offset": 2})).json()
    assert first["total"] == 3
    assert len(first["items"]) == 2
    assert {a["id"] for a in first["items"] + second["items"]} == ids


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
async def test_invalid_pagination(client, params) -> None:
    assert (await client.get(URL, params=params)).status_code == 422
