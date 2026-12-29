"""Guards for query counts, connection recovery and money correctness under load."""

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

import pytest
from argon2 import PasswordHasher
from sqlalchemy import event, text
from sqlalchemy.pool import NullPool

from app.core.security import needs_rehash
from app.db.session import build_engine
from app.models import LedgerEntry, Payment
from tests.conftest import TEST_URL

pytestmark = pytest.mark.asyncio


@contextmanager
def statements(db) -> Iterator[list[str]]:
    seen: list[str] = []

    def record(conn, cursor, statement, *args) -> None:
        seen.append(statement)

    engine = db.engine.sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


async def test_read_query_counts(client, db) -> None:
    account, other = await db.add_account("100.00"), await db.add_account()
    for path, limit in (
        (f"/api/v1/accounts/{account}", 2),  # auth, account
        (f"/api/v1/accounts/{account}/transactions", 4),  # + list, count
        ("/api/v1/payments", 3),  # auth, list, count
    ):
        with statements(db) as seen:
            assert (await client.get(path)).status_code == 200
        assert len(seen) <= limit, (path, seen)
    assert other


async def test_payment_query_count(db, pay, new_key) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    key = await new_key()
    with statements(db) as seen:
        assert (await pay(a, b, key=key)).status_code == 201
    # auth, lock key, lock accounts, payment, balances, ledger, key, audit
    queries = [s for s in seen if "set_config" not in s]  # pooled-mode timeouts
    assert len(queries) <= 8, seen


async def test_amounts_keep_two_places(client, db, pay, new_key) -> None:
    a, b = await db.add_account("500.00"), await db.add_account()
    key = await new_key()
    first = await pay(a, b, "250", key)
    stored = await client.get(f"/api/v1/payments/{first.json()['id']}")
    replay = await pay(a, b, "250.0", key)
    assert first.json()["amount"] == "250.00"
    assert first.json() == stored.json() == replay.json()


async def test_same_key_ten_times_at_once(db, pay, new_key) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    key = await new_key()
    responses = await asyncio.gather(*(pay(a, b, "60.00", key) for _ in range(10)))
    assert {r.status_code for r in responses} == {201}
    assert len({r.json()["id"] for r in responses}) == 1
    assert await db.count(Payment) == 1
    assert await db.balance(a) == Decimal("40.00")


async def test_balances_match_ledger_after_concurrency(db, pay) -> None:
    sender = await db.add_account("50.00")
    receivers = [await db.add_account() for _ in range(4)]
    await asyncio.gather(*(pay(sender, receivers[i % 4], "7.00") for i in range(16)))
    entries = await db.rows(LedgerEntry)
    moved = {account: Decimal(0) for account in [sender, *receivers]}
    for entry in entries:
        sign = 1 if entry.entry_type == "credit" else -1
        moved[entry.account_id] += sign * entry.amount
    assert await db.balance(sender) == Decimal("50.00") + moved[sender] == 1
    for account in receivers:
        assert await db.balance(account) == moved[account]
    assert await db.count(Payment) == 7


@pytest.mark.skipif(
    os.environ.get("DB_POOLER") == "true", reason="needs a direct connection"
)
async def test_dropped_idle_connection_is_replaced() -> None:
    engine = build_engine(TEST_URL, ping_idle_seconds=0, pool_size=1, max_overflow=0)
    killer = build_engine(TEST_URL, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            pid = await connection.scalar(text("SELECT pg_backend_pid()"))
        async with killer.begin() as connection:
            await connection.execute(
                text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}
            )
        async with engine.connect() as connection:
            assert await connection.scalar(text("SELECT pg_backend_pid()")) != pid
    finally:
        await engine.dispose()
        await killer.dispose()


@pytest.mark.parametrize(
    ("memory_kib", "expected"), [(19_456, True), (65_536, False), (131_072, False)]
)
async def test_password_hashes_are_never_weakened(memory_kib, expected) -> None:
    hasher = PasswordHasher(memory_cost=memory_kib, time_cost=3, parallelism=4)
    assert needs_rehash(hasher.hash("some-long-password")) is expected
