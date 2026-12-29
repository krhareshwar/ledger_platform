"""The frontend is served by the API, without changing how the API behaves."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

pytestmark = pytest.mark.asyncio


async def test_frontend_is_served_with_its_policy(anonymous) -> None:
    for path, kind in (
        ("/", "text/html"),
        ("/js/app.js", "javascript"),
        ("/css/style.css", "text/css"),
        ("/assets/favicon.svg", "image/svg"),
    ):
        response = await anonymous.get(path)
        assert response.status_code == 200, path
        assert kind in response.headers["content-type"]
        assert response.headers["cache-control"] == "no-cache"
        assert "default-src 'self'" in response.headers["content-security-policy"]


async def test_unchanged_files_are_not_resent(anonymous) -> None:
    etag = (await anonymous.get("/js/app.js")).headers["etag"]
    again = await anonymous.get("/js/app.js", headers={"If-None-Match": etag})
    assert again.status_code == 304


@pytest.mark.parametrize(
    "path", ["/js/../app/main.py", "/js/%2e%2e/%2e%2e/pyproject.toml", "/.env"]
)
async def test_other_files_are_not_reachable(anonymous, path) -> None:
    assert (await anonymous.get(path)).status_code == 404


async def test_api_keeps_json_errors_and_no_store(anonymous) -> None:
    response = await anonymous.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HTTP_ERROR"
    assert response.headers["cache-control"] == "no-store"


async def test_admin_can_ask_for_only_their_own_account(client, db, alice) -> None:
    await db.set_role(alice.id, "admin")
    own, other = await db.add_account(), await db.add_account()
    everything = (await client.get("/api/v1/accounts")).json()
    mine = (await client.get("/api/v1/accounts?mine=true")).json()
    assert everything["total"] == 2
    assert mine["total"] == 1
    assert mine["items"][0]["id"] == str(own) != str(other)


def production(**overrides) -> Settings:
    values = {
        "database_url": "postgresql+asyncpg://u@h/d",
        "jwt_secret": "s" * 32,
        "metrics_token": "m" * 16,
        "app_env": "production",
        "redis_url": None,
    }
    return Settings(_env_file=None, **values | overrides)


async def test_redis_is_needed_only_for_several_workers() -> None:
    assert production(web_concurrency=1).redis_url is None
    with pytest.raises(ValidationError, match="REDIS_URL"):
        production(web_concurrency=2)
    assert production(web_concurrency=2, redis_url="redis://r").redis_url
