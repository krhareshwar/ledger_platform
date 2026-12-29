"""Resource handling: sessions are returned and pool exhaustion fails cleanly."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import build_engine, get_db
from app.main import app
from tests.conftest import TEST_URL, session_override

pytestmark = pytest.mark.asyncio
URL = "/api/v1/accounts"


async def test_connections_are_returned(client) -> None:
    engine = build_engine(TEST_URL, pool_size=2, max_overflow=0, pool_timeout=5)
    app.dependency_overrides[get_db] = session_override(
        async_sessionmaker(engine, expire_on_commit=False)
    )
    try:
        responses = await asyncio.gather(*(client.get(URL) for _ in range(20)))
        assert all(r.status_code == 200 for r in responses)
        assert engine.pool.checkedout() == 0
    finally:
        await engine.dispose()


async def test_pool_exhaustion_returns_503(client) -> None:
    engine = build_engine(TEST_URL, pool_size=1, max_overflow=0, pool_timeout=0.2)
    app.dependency_overrides[get_db] = session_override(
        async_sessionmaker(engine, expire_on_commit=False)
    )
    try:
        async with engine.connect():  # hold the only connection
            response = await client.get(URL)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "DATABASE_TIMEOUT"
    finally:
        await engine.dispose()


async def test_request_body_limit(client) -> None:
    response = await client.post(URL, content=b"x" * 20_000)
    assert response.status_code == 413


async def test_request_id_and_security_headers(anonymous) -> None:
    response = await anonymous.get(
        "/health/live", headers={"X-Request-ID": "trace-12345678"}
    )
    assert response.headers["X-Request-ID"] == "trace-12345678"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


async def test_metrics(anonymous) -> None:
    await anonymous.get("/health/live")
    response = await anonymous.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text
