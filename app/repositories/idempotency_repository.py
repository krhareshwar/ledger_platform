from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.idempotency_key import IdempotencyKey


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, record: IdempotencyKey) -> IdempotencyKey:
        self._session.add(record)
        await self._session.flush()
        return record

    async def lock(self, key: str, user_id: UUID) -> IdempotencyKey | None:
        """Lock the caller's own key. Requests sharing a key now run one at a time."""
        statement = (
            select(IdempotencyKey)
            .where(IdempotencyKey.key == key, IdempotencyKey.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return await self._session.scalar(statement)

    async def purge_unused(self, now: datetime, batch_size: int) -> int:
        """Delete expired keys that never produced a payment. Used keys stay."""
        batch = (
            select(IdempotencyKey.key)
            .where(
                IdempotencyKey.payment_id.is_(None),
                IdempotencyKey.expires_at < now,
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        result = await self._session.execute(
            delete(IdempotencyKey)
            .where(IdempotencyKey.key.in_(batch))
            .execution_options(synchronize_session=False)
        )
        return result.rowcount
