import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.pool import NullPool

from app.db.session import build_engine, get_db
from app.main import app
from app.models import IdempotencyKey, LedgerEntry, Payment
from app.services.idempotency_service import IdempotencyService
from tests.conftest import TEST_URL, session_override

pytestmark = pytest.mark.asyncio


async def test_replay_returns_original(db, pay, new_key) -> None:
    KEY = await new_key()
    a, b = await db.add_account("100.00"), await db.add_account()
    first = await pay(a, b, "100", KEY)
    second = await pay(a, b, "100.00", KEY)  # same meaning; sender is now empty

    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert second.headers["Idempotent-Replayed"] == "true"
    assert await db.balance(a) == 0
    assert await db.count(Payment) == 1
    assert await db.count(LedgerEntry) == 2


async def test_different_payload_conflicts(db, pay, new_key) -> None:
    KEY = await new_key()
    a, b = await db.add_account("100.00"), await db.add_account()
    await pay(a, b, "10.00", KEY)
    response = await pay(a, b, "11.00", KEY)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert await db.balance(a) == Decimal("90.00")


async def test_failed_request_does_not_consume_key(db, pay, new_key) -> None:
    KEY = await new_key()
    a, b = await db.add_account("10.00"), await db.add_account("100.00")
    assert (await pay(a, b, "50.00", KEY)).status_code == 422
    await pay(b, a, "40.00", headers=await db.headers_for(b))
    assert (await pay(a, b, "50.00", KEY)).status_code == 201


@pytest.mark.parametrize("key", ["", "short", "has spaces here", "x" * 129])
async def test_bad_key(db, pay, client, key) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    response = await client.post(
        "/api/v1/payments",
        headers={"Idempotency-Key": key},
        json={
            "from_account_id": str(a),
            "to_account_id": str(b),
            "amount": "1.00",
            "currency": "INR",
        },
    )
    assert response.status_code == 400
    assert await db.count(Payment) == 0


async def test_concurrent_duplicates(db, pay, new_key) -> None:
    KEY = await new_key()
    # The sender can afford one transfer only: the duplicate must replay, not fail.
    a, b = await db.add_account("25.00"), await db.add_account()
    first, second = await db.run_while_locked(
        [a], pay(a, b, "25.00", KEY), pay(a, b, "25.00", KEY)
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert await db.balance(b) == Decimal("25.00")
    assert await db.count(Payment) == 1
    assert await db.count(LedgerEntry) == 2


async def test_concurrent_same_key_different_payload(db, pay, new_key) -> None:
    a, b, c = [await db.add_account("100.00") for _ in range(3)]
    key = await new_key()
    responses = await db.run_while_locked(
        [a], pay(a, b, key=key), pay(a, c, key=key)
    )
    assert sorted(r.status_code for r in responses) == [201, 409]
    assert await db.count(Payment) == 1
    assert await db.count(LedgerEntry) == 2


async def test_generated_keys_are_unique_and_stored(db, alice, new_key) -> None:
    keys = {await new_key() for _ in range(3)}
    stored = await db.rows(IdempotencyKey)
    assert {row.key for row in stored} == keys
    assert {row.user_id for row in stored} == {alice.id}


async def test_unknown_key_is_rejected(db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    response = await pay(a, b, key=str(uuid.uuid4()))
    assert response.json()["error"]["code"] == "UNKNOWN_IDEMPOTENCY_KEY"
    assert await db.count(Payment) == 0


async def test_key_belongs_to_one_user(db, pay, new_key, make_user) -> None:
    bob = await make_user()
    mine = await db.add_account("100.00")
    theirs = await db.add_account("100.00", owner=bob.id)
    key = await new_key()
    assert (await pay(mine, theirs, key=key)).status_code == 201

    response = await pay(theirs, mine, key=key, headers=bob.headers)
    assert response.json()["error"]["code"] == "UNKNOWN_IDEMPOTENCY_KEY"
    assert await db.count(Payment) == 1


async def test_expired_unused_key(db, pay, new_key) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    key = await new_key()
    async with db.sessions.begin() as session:
        record = await session.get(IdempotencyKey, key)
        record.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    response = await pay(a, b, key=key)
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_EXPIRED"
    async with db.sessions() as session:
        assert await IdempotencyService(session).purge_unused() == 1


async def test_used_key_survives_purge_and_restart(db, pay, new_key) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    key = await new_key()
    first = await pay(a, b, key=key)
    async with db.sessions.begin() as session:
        record = await session.get(IdempotencyKey, key)
        record.expires_at = datetime.now(UTC) - timedelta(days=1)
    async with db.sessions() as session:
        assert await IdempotencyService(session).purge_unused() == 0

    # A "restarted" process: new engine and sessions, same database.
    restarted = build_engine(TEST_URL, poolclass=NullPool)
    app.dependency_overrides[get_db] = session_override(
        async_sessionmaker(restarted, expire_on_commit=False)
    )
    try:
        second = await pay(a, b, key=key)
    finally:
        await restarted.dispose()
    assert second.json() == first.json()
    assert await db.count(Payment) == 1
