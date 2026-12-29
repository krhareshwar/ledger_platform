from datetime import timedelta

import pytest

from app.core.security import create_access_token, decode_access_token
from app.main import app
from app.models import AuditLog, User
from tests.conftest import PASSWORD

pytestmark = pytest.mark.asyncio
AUTH = "/api/v1/auth"


async def test_register_hashes_password(anonymous, db) -> None:
    body = {"email": "New.Person@Example.com", "password": PASSWORD}
    response = await anonymous.post(f"{AUTH}/register", json=body)
    assert response.status_code == 201
    assert response.json()["email"] == "new.person@example.com"
    assert response.json()["role"] == "user"
    assert "password" not in response.text
    (user,) = await db.rows(User)
    assert user.password_hash.startswith("$argon2id$")


async def test_duplicate_email(anonymous) -> None:
    body = {"email": "a@example.com", "password": PASSWORD}
    await anonymous.post(f"{AUTH}/register", json=body)
    body["email"] = "A@example.com"
    response = await anonymous.post(f"{AUTH}/register", json=body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_EMAIL"


@pytest.mark.parametrize(
    "extra", [{"role": "admin"}, {"password": "short"}, {"email": "not-an-email"}]
)
async def test_invalid_registration(anonymous, db, extra) -> None:
    body = {"email": "a@example.com", "password": PASSWORD, **extra}
    assert (await anonymous.post(f"{AUTH}/register", json=body)).status_code == 422
    assert await db.count(User) == 0


async def test_login_failures_look_identical(anonymous, alice) -> None:
    errors = []
    for email in (alice.email, "nobody@example.com"):
        body = {"email": email, "password": "wrong-password-here"}
        response = await anonymous.post(f"{AUTH}/login", json=body)
        assert response.status_code == 401
        error = response.json()["error"]
        errors.append((error["code"], error["message"]))
    assert errors[0] == errors[1]


async def test_me(client, alice) -> None:
    response = await client.get(f"{AUTH}/me")
    assert response.json()["id"] == str(alice.id)


@pytest.mark.parametrize("header", ["", "Bearer garbage", "Basic abc"])
async def test_invalid_token(anonymous, header) -> None:
    response = await anonymous.get(f"{AUTH}/me", headers={"Authorization": header})
    assert response.status_code == 401


async def test_expired_access_token(anonymous, alice) -> None:
    _, session_id = decode_access_token(alice.access_token)
    token = create_access_token(alice.id, session_id, timedelta(seconds=-1))
    headers = {"Authorization": f"Bearer {token}"}
    assert (await anonymous.get(f"{AUTH}/me", headers=headers)).status_code == 401


async def test_refresh_rotates_and_reuse_revokes(anonymous, alice, db) -> None:
    old = {"refresh_token": alice.refresh_token}
    first = await anonymous.post(f"{AUTH}/refresh", json=old)
    assert first.status_code == 200
    new = first.json()
    assert new["refresh_token"] != alice.refresh_token

    assert (await anonymous.post(f"{AUTH}/refresh", json=old)).status_code == 401
    # Reuse revoked the whole session, including the newest tokens.
    replacement = {"refresh_token": new["refresh_token"]}
    again = await anonymous.post(f"{AUTH}/refresh", json=replacement)
    assert again.status_code == 401
    headers = {"Authorization": f"Bearer {new['access_token']}"}
    assert (await anonymous.get(f"{AUTH}/me", headers=headers)).status_code == 401
    assert "auth.refresh_reused" in {e.event_type for e in await db.rows(AuditLog)}


async def test_logout_revokes_both_tokens(anonymous, alice) -> None:
    body = {"refresh_token": alice.refresh_token}
    assert (await anonymous.post(f"{AUTH}/logout", json=body)).status_code == 204
    assert (await anonymous.post(f"{AUTH}/refresh", json=body)).status_code == 401
    me = await anonymous.get(f"{AUTH}/me", headers=alice.headers)
    assert me.status_code == 401


async def test_rate_limit(anonymous) -> None:
    # The per-address limit is 1000 in tests; use it up directly.
    for _ in range(1000):
        await app.state.rate_limiter.allow("auth:127.0.0.1", 1000, 60)
    body = {"email": "a@example.com", "password": PASSWORD}
    response = await anonymous.post(f"{AUTH}/login", json=body)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert response.headers["Retry-After"] == "60"
