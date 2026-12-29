"""Check the application's database connection without changing anything.

Usage: uv run python -m scripts.check_database
"""

import asyncio

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine
from app.db.url import parse_database_url


async def main() -> None:
    settings = get_settings()
    target = parse_database_url(settings.database_url, settings.db_pooler)
    print(f"Connecting to {target.description}")
    try:
        async with get_engine().connect() as connection:
            version = await connection.scalar(text("SHOW server_version"))
            has_table = await connection.scalar(
                text("SELECT to_regclass('alembic_version') IS NOT NULL")
            )
            revision = (
                await connection.scalar(text("SELECT version_num FROM alembic_version"))
                if has_table
                else "none"
            )
    except Exception as error:  # noqa: BLE001 - report any failure without a traceback
        raise SystemExit(f"Connection failed: {type(error).__name__}: {error}") from None
    finally:
        await get_engine().dispose()
    print(f"Connected. PostgreSQL {version}, migration revision: {revision}")


if __name__ == "__main__":
    asyncio.run(main())
