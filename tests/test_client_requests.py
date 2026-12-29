"""Requests shaped like a real client's: each one carries its own headers.

The other tests use a client with a preset, always-correct Authorization header.
"""

import logging

import pytest

from app.main import app

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PUBLIC = {f"{API}/auth/{name}" for name in ("register", "login", "refresh", "logout")}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_full_flow_with_explicit_headers(anonymous, db) -> None:
    credentials = {"email": "Client@example.com", "password": "a-long-client-password"}
    registered = await anonymous.post(f"{API}/auth/register", json=credentials)
    assert registered.status_code == 201
    login = await anonymous.post(f"{API}/auth/login", json=credentials)
    assert login.status_code == 200
    headers = bearer(login.json()["access_token"])

    me = await anonymous.get(f"{API}/auth/me", headers=headers)
    assert me.status_code == 200

    created = await anonymous.post(
        f"{API}/accounts",
        headers=headers,
        json={"owner_name": "Arun", "currency": "INR"},
    )
    assert created.status_code == 201
    sender = created.json()["id"]
    listed = await anonymous.get(f"{API}/accounts", headers=headers)
    assert listed.json()["total"] == 1
    fetched = await anonymous.get(f"{API}/accounts/{sender}", headers=headers)
    assert fetched.status_code == 200

    # Users cannot fund themselves, so the balance is set directly.
    assert registered.json()["id"] == created.json()["owner_user_id"]
    await db.set_balance(sender, "100.00")
    receiver = await db.add_account()

    key = await anonymous.post(f"{API}/idempotency-keys", headers=headers)
    assert key.status_code == 201
    paid = await anonymous.post(
        f"{API}/payments",
        headers={**headers, "Idempotency-Key": key.json()["key"]},
        json={
            "from_account_id": sender,
            "to_account_id": str(receiver),
            "amount": "25.00",
            "currency": "INR",
        },
    )
    assert paid.status_code == 201
    history = await anonymous.get(f"{API}/payments", headers=headers)
    assert history.json()["total"] == 1


async def test_lowercase_scheme_is_accepted(anonymous, make_user) -> None:
    user = await make_user()
    headers = {"Authorization": f"bearer {user.access_token}"}
    assert (await anonymous.get(f"{API}/auth/me", headers=headers)).status_code == 200


@pytest.mark.parametrize(
    ("template", "reason"),
    [
        ("", "missing_or_not_bearer"),
        ("{access}", "missing_or_not_bearer"),
        ("Bearer Bearer {access}", "token_has_spaces_or_quotes"),
        ('Bearer "{access}"', "token_has_spaces_or_quotes"),
        ("Bearer {refresh}", "invalid_or_expired_token"),
    ],
)
async def test_common_token_mistakes(
    anonymous, make_user, caplog, template, reason
) -> None:
    user = await make_user()
    header = template.format(access=user.access_token, refresh=user.refresh_token)
    caplog.set_level(logging.INFO, logger="app")

    response = await anonymous.get(
        f"{API}/accounts", headers={"Authorization": header}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_FAILED"
    assert reason in [getattr(r, "reason", None) for r in caplog.records]
    assert user.access_token not in caplog.text
    assert user.refresh_token not in caplog.text


async def test_logged_out_token_reason(anonymous, make_user, caplog) -> None:
    user = await make_user()
    body = {"refresh_token": user.refresh_token}
    await anonymous.post(f"{API}/auth/logout", json=body)
    caplog.set_level(logging.INFO, logger="app")

    response = await anonymous.get(f"{API}/accounts", headers=user.headers)

    assert response.status_code == 401
    reasons = [getattr(r, "reason", None) for r in caplog.records]
    assert "session_revoked_or_user_inactive" in reasons


# The tests below check what Swagger is told to send.


async def test_openapi_marks_protected_routes() -> None:
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith(API):
            continue
        for operation in operations.values():
            expected = None if path in PUBLIC else [{"AccessToken": []}]
            assert operation.get("security") == expected, path


@pytest.mark.parametrize("schema", ["PaymentCreate", "FundingCreate"])
async def test_openapi_amount_is_a_string(schema) -> None:
    amount = app.openapi()["components"]["schemas"][schema]["properties"]["amount"]
    assert amount["type"] == "string"
    assert "anyOf" not in amount
    assert amount["examples"] == ["250.00"]


async def test_openapi_says_idempotency_key_is_required() -> None:
    operation = app.openapi()["paths"][f"{API}/payments"]["post"]
    header = next(
        p for p in operation["parameters"] if p["name"] == "Idempotency-Key"
    )
    assert header["in"] == "header"
    assert header["description"].startswith("Required")
