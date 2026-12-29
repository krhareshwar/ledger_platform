import asyncio
from decimal import Decimal

import pytest

from app.models import LedgerEntry, Payment

pytestmark = pytest.mark.asyncio


async def test_two_transfers_cannot_overspend(db, pay) -> None:
    a, b, c = [await db.add_account(x) for x in ("100.00", "0.00", "0.00")]
    responses = await db.run_while_locked(
        [a], pay(a, b, "80.00"), pay(a, c, "80.00")
    )
    assert sorted(r.status_code for r in responses) == [201, 422]
    assert await db.balance(a) == Decimal("20.00")
    assert await db.balance(b) + await db.balance(c) == Decimal("80.00")
    assert await db.count(Payment) == 1
    assert await db.count(LedgerEntry) == 2


async def test_many_transfers_stay_consistent(db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account()
    responses = await asyncio.gather(*(pay(a, b, "10.00") for _ in range(20)))
    assert sum(r.status_code == 201 for r in responses) == 10
    assert sum(r.status_code == 422 for r in responses) == 10
    assert await db.balance(a) == 0
    assert await db.balance(b) == Decimal("100.00")
    entries = await db.rows(LedgerEntry)
    for account, entry_type in ((a, "debit"), (b, "credit")):
        total = sum(
            e.amount
            for e in entries
            if e.account_id == account and e.entry_type == entry_type
        )
        assert total == Decimal("100.00")


async def test_opposite_directions_do_not_deadlock(db, pay) -> None:
    a, b = await db.add_account("100.00"), await db.add_account("100.00")
    other = await db.headers_for(b)
    responses = await asyncio.gather(
        *(pay(a, b, "1.00") for _ in range(10)),
        *(pay(b, a, "1.00", headers=other) for _ in range(10)),
    )
    assert all(r.status_code == 201 for r in responses)
    assert await db.balance(a) == await db.balance(b) == Decimal("100.00")
