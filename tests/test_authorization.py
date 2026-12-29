import uuid
from decimal import Decimal

import pytest

from app.models import AuditLog, LedgerEntry, Payment

pytestmark = pytest.mark.asyncio
ACCOUNTS = "/api/v1/accounts"
ADMIN = "/api/v1/admin/accounts"


async def test_login_required(anonymous) -> None:
    some_id = uuid.uuid4()
    for path in (ACCOUNTS, f"{ACCOUNTS}/{some_id}", f"/api/v1/payments/{some_id}"):
        assert (await anonymous.get(path)).status_code == 401


async def test_other_users_data_is_hidden(client, db, pay, make_user) -> None:
    bob = await make_user()
    a, b = await db.add_account("100.00"), await db.add_account()
    payment_id = (await pay(a, b)).json()["id"]

    for path in (
        f"{ACCOUNTS}/{a}",
        f"{ACCOUNTS}/{a}/transactions",
        f"/api/v1/payments/{payment_id}",
    ):
        assert (await client.get(path, headers=bob.headers)).status_code == 404
    for path in (ACCOUNTS, "/api/v1/payments"):
        assert (await client.get(path, headers=bob.headers)).json()["total"] == 0


async def test_cannot_spend_someone_elses_money(db, pay, make_user) -> None:
    bob = await make_user()
    victim = await db.add_account("100.00")
    thief = await db.add_account(owner=bob.id)
    response = await pay(victim, thief, headers=bob.headers)
    assert response.status_code == 404
    assert await db.balance(victim) == Decimal("100.00")
    assert await db.count(Payment) == 0


async def test_admin_permissions(client, db, pay, new_key, make_user) -> None:
    admin = await make_user()
    await db.set_role(admin.id, "admin")
    account = await db.add_account()

    assert (await client.get(f"{ACCOUNTS}/{account}", headers=admin.headers)).is_success
    # Admins still cannot spend a user's money.
    other = await db.add_account(owner=admin.id)
    assert (await pay(account, other, headers=admin.headers)).status_code == 404

    body = {"amount": "50.00", "currency": "INR"}
    headers = {**admin.headers, "Idempotency-Key": await new_key(admin.headers)}
    first = await client.post(f"{ADMIN}/{account}/fund", json=body, headers=headers)
    second = await client.post(f"{ADMIN}/{account}/fund", json=body, headers=headers)
    assert first.status_code == 201
    assert second.json() == first.json()
    assert await db.balance(account) == Decimal("50.00")
    assert await db.count(LedgerEntry) == 2
    assert "admin.account_funded" in {e.event_type for e in await db.rows(AuditLog)}

    frozen = await client.patch(
        f"{ADMIN}/{account}/status",
        json={"status": "inactive"},
        headers=admin.headers,
    )
    assert frozen.json()["status"] == "inactive"


async def test_normal_user_is_not_admin(client, db) -> None:
    account = await db.add_account()
    response = await client.patch(
        f"{ADMIN}/{account}/status", json={"status": "inactive"}
    )
    assert response.status_code == 403
    funding = await client.post(
        f"{ADMIN}/{account}/fund",
        json={"amount": "1.00", "currency": "INR"},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert funding.status_code == 403
    assert await db.balance(account) == 0


async def test_admin_cannot_reassign_ownership(client, db, make_user) -> None:
    admin = await make_user()
    await db.set_role(admin.id, "admin")
    account = await db.add_account()
    before = (await client.get(f"{ACCOUNTS}/{account}")).json()

    response = await client.post(
        f"{ADMIN}/{account}/owner",
        json={"user_id": str(admin.id)},
        headers=admin.headers,
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ACCOUNT_ALREADY_OWNED"
    assert (await client.get(f"{ACCOUNTS}/{account}")).json() == before
