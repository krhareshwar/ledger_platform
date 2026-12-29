import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.principal import Principal
from app.models.idempotency_key import IdempotencyKey
from app.repositories.idempotency_repository import IdempotencyRepository


class IdempotencyService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._keys = IdempotencyRepository(session)

    async def create_key(self, principal: Principal) -> IdempotencyKey:
        lifetime = timedelta(hours=get_settings().idempotency_key_hours)
        record = IdempotencyKey(
            key=str(uuid.uuid4()),
            user_id=principal.id,
            expires_at=datetime.now(UTC) + lifetime,
        )
        async with self._session.begin():
            return await self._keys.create(record)

    async def purge_unused(self, batch_size: int = 1000) -> int:
        async with self._session.begin():
            return await self._keys.purge_unused(datetime.now(UTC), batch_size)
