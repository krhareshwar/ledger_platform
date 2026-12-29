"""Delete expired keys that were never used. Run daily from a scheduler."""

import asyncio

from app.db.session import get_engine, get_sessionmaker
from app.services.idempotency_service import IdempotencyService

BATCH_SIZE = 1000


async def main() -> None:
    total = 0
    async with get_sessionmaker()() as session:
        service = IdempotencyService(session)
        while True:
            deleted = await service.purge_unused(BATCH_SIZE)
            total += deleted
            if deleted < BATCH_SIZE:
                break
    await get_engine().dispose()
    print(f"Purged {total} unused keys")


if __name__ == "__main__":
    asyncio.run(main())
