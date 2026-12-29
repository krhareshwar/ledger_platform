from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ledger_entry import LedgerEntry


class LedgerRepository:
    """Append and read only. There are intentionally no update or delete methods."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entries: Sequence[LedgerEntry]) -> None:
        self._session.add_all(entries)
        await self._session.flush()

    async def list_for_account(
        self, account_id: UUID, limit: int, offset: int
    ) -> Sequence[Row]:
        statement = (
            select(
                LedgerEntry.id,
                LedgerEntry.payment_id,
                LedgerEntry.account_id,
                LedgerEntry.entry_type,
                LedgerEntry.amount,
                LedgerEntry.created_at,
            )
            .where(LedgerEntry.account_id == account_id)
            .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).all()

    async def count_for_account(self, account_id: UUID) -> int:
        statement = (
            select(func.count())
            .select_from(LedgerEntry)
            .where(LedgerEntry.account_id == account_id)
        )
        return await self._session.scalar(statement) or 0
