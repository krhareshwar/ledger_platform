"""Connection strings, hosting settings and secrets safety."""

import ssl
import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.db.session import build_engine, read_only
from app.db.url import parse_database_url
from tests.conftest import TEST_URL

pytestmark = pytest.mark.asyncio
NEON = (
    "postgresql://app:s3cret@ep-cool-name-123{}.ap-southeast-1.aws.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)


@pytest.mark.parametrize(("suffix", "pooled"), [("-pooler", True), ("", False)])
async def test_neon_string_is_converted(suffix, pooled) -> None:
    target = parse_database_url(NEON.format(suffix))
    assert target.url.drivername == "postgresql+asyncpg"
    assert not target.url.query  # asyncpg would reject sslmode and channel_binding
    assert target.pooled is pooled
    assert isinstance(target.ssl, ssl.SSLContext)
    assert target.ssl.verify_mode is ssl.CERT_REQUIRED and target.ssl.check_hostname
    assert "s3cret" not in target.description


async def test_local_url_has_no_tls_setting() -> None:
    target = parse_database_url("postgresql+asyncpg://u:p@localhost:5432/db")
    assert target.ssl is None and not target.pooled


@pytest.mark.parametrize("bad", ["mysql://u:s3cret@h/db", "s3cret nonsense"])
async def test_bad_url_does_not_echo_the_password(bad) -> None:
    with pytest.raises(ValueError) as error:
        parse_database_url(bad)
    assert "s3cret" not in str(error.value)


def settings(**values) -> Settings:
    base = {"database_url": "postgresql://u:s3cret@h/d", "jwt_secret": "j" * 40}
    return Settings(_env_file=None, **base | values)


async def test_configuration_errors_hide_secrets() -> None:
    with pytest.raises(ValidationError) as error:
        settings(app_env="production", metrics_token=None)
    assert "s3cret" not in str(error.value) and "jjjj" not in str(error.value)


async def test_host_lists_accept_two_formats() -> None:
    assert settings(allowed_hosts="a.com, b.com").allowed_hosts == ["a.com", "b.com"]
    assert settings(allowed_hosts='["a.com"]').allowed_hosts == ["a.com"]


async def test_vercel_adjustments() -> None:
    values = {
        "app_env": "production",
        "metrics_token": "m" * 20,
        "vercel": "1",
        "redis_url": None,
        "vercel_url": "ledger-abc.vercel.app",
    }
    with pytest.raises(ValidationError, match="RATE_LIMIT_PER_INSTANCE"):
        settings(**values)
    result = settings(**values, rate_limit_per_instance=True)
    assert "ledger-abc.vercel.app" in result.allowed_hosts
    assert result.db_pool_size == 5


async def test_forwarded_address_is_trusted_only_on_vercel(
    anonymous, monkeypatch
) -> None:
    seen: list[str] = []

    async def record(request, key, limit) -> None:
        seen.append(key)

    monkeypatch.setattr("app.api.dependencies.enforce_rate_limit", record)
    body = {"email": f"{uuid.uuid4().hex}@example.com", "password": "x" * 12}
    headers = {"X-Forwarded-For": "203.0.113.9"}
    await anonymous.post("/api/v1/auth/register", json=body, headers=headers)
    monkeypatch.setattr(get_settings(), "vercel", "1")
    await anonymous.post("/api/v1/auth/register", json=body, headers=headers)
    assert seen == ["auth:127.0.0.1", "auth:203.0.113.9"]


async def test_pooled_mode_limits_transactions(migrated) -> None:
    engine = build_engine(TEST_URL, pooled=True, poolclass=NullPool)
    sessions = async_sessionmaker(engine)
    try:
        async with sessions() as session, session.begin():
            assert await session.scalar(text("SHOW lock_timeout")) == "5s"
            assert await session.scalar(text("SHOW statement_timeout")) == "10s"
        async with sessions() as session, read_only(session):
            assert await session.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()
