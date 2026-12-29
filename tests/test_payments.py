import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import DBAPIError

from app.models import LedgerEntry, Payment
from app.repositories.ledger_repository import LedgerRepository

pytestmark = pytest.mark.asyncio


async def assert_nothing_moved(db, sender, receiver) -> None:
    assert await db.balance(sender) == Decimal("100.00")
    assert await db.balance(receiver) == 0
    assert await db.count(Payment) == 0
    assert await db.count(LedgerEntry) == 0


async def test_successful_transfer(client, db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    response = await pay(a, b, "25.50")
    body = response.json()

    assert response.status_code == 201
    assert body["status"] == "completed"
    assert body["amount"] == "25.50"
    assert body["completed_at"] is not None
    assert await db.balance(a) == Decimal("74.50")
    assert await db.balance(b) == Decimal("25.50")

    entries = await db.rows(LedgerEntry)
    assert {(e.account_id, e.entry_type, e.amount) for e in entries} == {
        (a, "debit", Decimal("25.50")),
        (b, "credit", Decimal("25.50")),
    }
    assert len(entries) == 2
    assert {str(e.payment_id) for e in entries} == {body["id"]}
    assert (await client.get(f"/api/v1/payments/{body['id']}")).json() == body


async def test_history_is_newest_first(client, db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    await pay(a, b, "10.00")
    await pay(a, b, "20.00")
    url = f"/api/v1/accounts/{a}/transactions"
    page = (await client.get(url, params={"limit": 1})).json()
    assert page["total"] == 2
    assert page["items"][0]["amount"] == "20.00"
    older = (await client.get(url, params={"limit": 1, "offset": 1})).json()
    assert older["items"][0]["amount"] == "10.00"


@pytest.mark.parametrize("amount", ["0", "0.00", "-1.00", "1.001", "NaN", 10, 0.1])
async def test_invalid_amount(db, pay, amount) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    response = await pay(a, b, amount)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_AMOUNT"
    await assert_nothing_moved(db, a, b)


async def test_insufficient_funds(db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    response = await pay(a, b, "100.01")
    assert response.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    await assert_nothing_moved(db, a, b)


async def test_same_account(db, pay) -> None:
    a = await db.add_account("100.00")
    response = await pay(a, a)
    assert response.json()["error"]["code"] == "SAME_ACCOUNT"
    assert await db.count(Payment) == 0


@pytest.mark.parametrize("inactive_side", ["sender", "receiver"])
async def test_inactive_account(db, pay, inactive_side) -> None:
    a = await db.add_account(
        "100.00", "inactive" if inactive_side == "sender" else "active"
    )
    b = await db.add_account(
        status="inactive" if inactive_side == "receiver" else "active"
    )
    response = await pay(a, b)
    assert response.status_code == 409
    await assert_nothing_moved(db, a, b)


async def test_unknown_and_malformed_ids(client, db, pay) -> None:
    a = await db.add_account("100.00")
    assert (await pay(a, uuid.uuid4())).status_code == 404
    assert (await pay(uuid.uuid4(), a)).status_code == 404
    assert (await pay("not-a-uuid", a)).status_code == 422
    missing = await client.get(f"/api/v1/payments/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert await db.count(Payment) == 0


async def test_failure_midway_rolls_everything_back(db, pay, monkeypatch) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    original_add = LedgerRepository.add

    async def add_then_fail(self, entries) -> None:
        await original_add(self, entries)
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(LedgerRepository, "add", add_then_fail)
    response = await pay(a, b)
    assert response.status_code == 500
    assert "secret" not in response.text
    await assert_nothing_moved(db, a, b)


async def test_ledger_cannot_be_changed(db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    await pay(a, b)
    with pytest.raises(DBAPIError):
        async with db.sessions.begin() as session:
            await session.execute(delete(LedgerEntry))
    assert await db.count(LedgerEntry) == 2
