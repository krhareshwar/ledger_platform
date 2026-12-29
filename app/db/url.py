"""Turn a connection string, as Neon shows it, into what SQLAlchemy and asyncpg need."""

import ssl
from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

DRIVER = "postgresql+asyncpg"
# libpq options that asyncpg does not accept as keyword arguments.
LIBPQ_ONLY = ("sslmode", "ssl", "channel_binding")


@dataclass(frozen=True, slots=True)
class DatabaseTarget:
    url: URL
    ssl: ssl.SSLContext | str | bool | None
    pooled: bool  # True behind a transaction-mode pooler such as PgBouncer

    @property
    def description(self) -> str:
        """Safe to print: no user name or password."""
        kind = "pooled" if self.pooled else "direct"
        return f"{self.url.host}/{self.url.database} ({kind})"


def is_pooler_host(host: str | None) -> bool:
    """Neon names its pooled endpoints ep-something-pooler.region..."""
    return bool(host) and host.split(".")[0].endswith("-pooler")


def parse_database_url(value: str, pooled: bool | None = None) -> DatabaseTarget:
    try:
        url = make_url(value.strip())
    except (ArgumentError, ValueError):
        # The original message would echo the string, password included.
        raise ValueError("The database URL is not a valid connection string") from None
    if url.drivername not in ("postgres", "postgresql", DRIVER):
        raise ValueError("The database URL must start with postgresql://")

    mode = url.query.get("sslmode") or url.query.get("ssl")
    neon = (url.host or "").endswith(".neon.tech")
    tls: ssl.SSLContext | str | bool | None = None
    if mode == "disable":
        tls = False
    elif neon or mode in ("verify-ca", "verify-full"):
        tls = ssl.create_default_context()  # checks the certificate and host name
    elif mode:
        tls = str(mode)

    url = url.set(drivername=DRIVER).difference_update_query(LIBPQ_ONLY)
    return DatabaseTarget(
        url, tls, is_pooler_host(url.host) if pooled is None else pooled
    )


def tls_arguments(target: DatabaseTarget) -> dict[str, Any]:
    return {} if target.ssl is None else {"ssl": target.ssl}
