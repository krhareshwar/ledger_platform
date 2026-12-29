import pytest

pytestmark = pytest.mark.asyncio


async def test_health(client) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "up"}


async def test_health_when_database_is_down(client, monkeypatch) -> None:
    async def fail(_) -> None:
        raise OSError("secret connection detail")

    monkeypatch.setattr("app.api.health.ping_database", fail)
    response = await client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "down"}


async def test_live_and_ready(anonymous) -> None:
    assert (await anonymous.get("/health/live")).json() == {"status": "ok"}
    ready = await anonymous.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["rate_limiter"] == "up"
