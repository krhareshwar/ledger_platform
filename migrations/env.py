import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app import models  # noqa: F401  (registers models on Base.metadata)
from app.core.config import MigrationSettings
from app.db.base import Base
from app.db.url import DatabaseTarget, is_pooler_host, parse_database_url, tls_arguments

target_metadata = Base.metadata


def database_target() -> DatabaseTarget:
    # Tests set sqlalchemy.url. Otherwise prefer the direct connection.
    configured = context.config.get_main_option("sqlalchemy.url")
    if not configured:
        settings = MigrationSettings()
        configured = settings.migration_database_url or settings.database_url
    if not configured:
        raise SystemExit("Set MIGRATION_DATABASE_URL (or DATABASE_URL)")
    target = parse_database_url(configured)
    if is_pooler_host(target.url.host):
        raise SystemExit(
            "Migrations need the direct connection string (host without -pooler). "
            "Set MIGRATION_DATABASE_URL."
        )
    return target


def run_migrations_offline() -> None:
    context.configure(
        url=database_target().url,
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_sync_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    target = database_target()
    engine = create_async_engine(
        target.url, poolclass=NullPool, connect_args=tls_arguments(target)
    )
    async with engine.connect() as connection:
        await connection.run_sync(run_sync_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
