import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any
from uuid import uuid4

from sqlalchemy import event, exc, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.db.url import parse_database_url, tls_arguments

LOCK_TIMEOUT_MS = "5000"
STATEMENT_TIMEOUT_MS = "10000"


def _ping_idle_connections(engine: AsyncEngine, max_idle: float) -> None:
    """Check a connection only if it sat unused long enough to have gone stale.

    SQLAlchemy's pool_pre_ping costs three round trips on every checkout.
    """

    @event.listens_for(engine.sync_engine, "checkin")
    def remember(dbapi_connection: Any, record: Any) -> None:
        record.info["idle_since"] = time.monotonic()

    @event.listens_for(engine.sync_engine, "checkout")
    def check(dbapi_connection: Any, record: Any, proxy: Any) -> None:
        idle_since = record.info.get("idle_since")
        if idle_since is None or time.monotonic() - idle_since < max_idle:
            return
        try:
            engine.dialect.do_ping(dbapi_connection)
        except Exception as error:
            # The pool discards this connection and hands out a new one.
            raise exc.DisconnectionError() from error


def _limit_each_transaction(engine: AsyncEngine) -> None:
    """Poolers reject startup settings, so set the timeouts inside each transaction."""

    @event.listens_for(engine.sync_engine, "begin")
    def set_timeouts(connection: Any) -> None:
        if connection.get_execution_options().get("isolation_level") == "AUTOCOMMIT":
            return  # read-only work, outside any transaction
        connection.exec_driver_sql(
            "SELECT set_config('lock_timeout', "
            f"'{LOCK_TIMEOUT_MS}', true), "
            f"set_config('statement_timeout', '{STATEMENT_TIMEOUT_MS}', true)"
        )


def _connect_arguments(pooled: bool) -> dict[str, Any]:
    arguments: dict[str, Any] = {"timeout": 10}  # a sleeping Neon database must wake
    if pooled:
        # The next transaction may run on another server connection, so do not
        # cache prepared statements, and give each one a unique name.
        arguments["statement_cache_size"] = 0
        arguments["prepared_statement_cache_size"] = 0
        arguments["prepared_statement_name_func"] = lambda: f"__ledger_{uuid4().hex}__"
    else:
        arguments["server_settings"] = {
            "lock_timeout": LOCK_TIMEOUT_MS,
            "statement_timeout": STATEMENT_TIMEOUT_MS,
        }
    return arguments


def build_engine(
    url: str,
    ping_idle_seconds: float = 30,
    pooled: bool | None = None,
    **options: Any,
) -> AsyncEngine:
    if pooled is None:
        pooled = get_settings().db_pooler
    target = parse_database_url(url, pooled)
    engine = create_async_engine(
        target.url,
        # The payment workflow relies on each statement seeing newly committed rows.
        isolation_level="READ COMMITTED",
        hide_parameters=True,  # keep user data out of exception logs
        connect_args=_connect_arguments(target.pooled) | tls_arguments(target),
        **options,
    )
    _ping_idle_connections(engine, ping_idle_seconds)
    if target.pooled:
        _limit_each_transaction(engine)
    return engine


@lru_cache
def get_engine() -> AsyncEngine:
    """One engine (connection pool) per process, created on first use."""
    settings = get_settings()
    return build_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        ping_idle_seconds=settings.db_ping_idle_seconds,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """One session per request. Closing it rolls back anything uncommitted."""
    async with get_sessionmaker()() as session:
        yield session


@asynccontextmanager
async def read_only(session: AsyncSession) -> AsyncIterator[None]:
    """Run reads without BEGIN/COMMIT round trips, then release the connection.

    Under READ COMMITTED each statement already sees its own snapshot, so reads
    behave the same. Never use this for writes or row locks.
    """
    await session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
    try:
        yield
    finally:
        await session.commit()


async def ping_database(session: AsyncSession) -> None:
    async with asyncio.timeout(10), read_only(session):
        await session.execute(text("SELECT 1"))
