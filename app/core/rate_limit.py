"""Fixed-window rate limiting: Redis when configured, else bounded process memory."""

import time
from typing import Protocol


class RateLimiter(Protocol):
    async def allow(self, key: str, limit: int, window: int) -> bool: ...
    async def ping(self) -> None: ...
    async def close(self) -> None: ...


class MemoryRateLimiter:
    """For a single process. Limits are NOT shared between processes."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self._hits: dict[str, tuple[int, float]] = {}  # key -> (count, window end)
        self._max_keys = max_keys

    async def allow(self, key: str, limit: int, window: int) -> bool:
        now = time.monotonic()
        count, ends = self._hits.get(key, (0, now + window))
        if ends <= now:
            count, ends = 0, now + window
        if key not in self._hits and len(self._hits) >= self._max_keys:
            self._hits = {k: v for k, v in self._hits.items() if v[1] > now}
            if len(self._hits) >= self._max_keys:
                return False  # stay bounded even under a flood of distinct keys
        self._hits[key] = (count + 1, ends)
        return count < limit

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        self._hits.clear()


class RedisRateLimiter:
    """Shared by all workers and instances. Requires Redis 7 or newer."""

    def __init__(self, url: str) -> None:
        # Imported here so a single-process server does not load the library.
        from redis.asyncio import BlockingConnectionPool, Redis

        # Without a limit the pool grows to the highest concurrency ever seen.
        pool = BlockingConnectionPool.from_url(
            url,
            max_connections=10,
            timeout=1,
            socket_timeout=1,
            socket_connect_timeout=1,
        )
        self._redis = Redis.from_pool(pool)

    async def allow(self, key: str, limit: int, window: int) -> bool:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(f"rate:{key}")
            pipe.expire(f"rate:{key}", window, nx=True)
            count, _ = await pipe.execute()
        return count <= limit

    async def ping(self) -> None:
        await self._redis.ping()

    async def close(self) -> None:
        await self._redis.aclose()


def build_rate_limiter(redis_url: str | None) -> RateLimiter:
    return RedisRateLimiter(redis_url) if redis_url else MemoryRateLimiter()
