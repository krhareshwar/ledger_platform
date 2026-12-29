"""Browser -> FastAPI -> PostgreSQL, through every page and button.

Starts its own server against TEST_DATABASE_URL (guarded by tests/conftest.py).
One-time setup: uv run playwright install chromium
"""

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect, sync_playwright
from sqlalchemy import text
from sqlalchemy.pool import NullPool

from app.db.session import build_engine
from tests.conftest import ROOT, TEST_URL

PASSWORD = "e2e-password-123456"
SESSION = "ledger.session"


async def reset_database() -> None:
    engine = build_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE users, accounts CASCADE"))
        await connection.execute(
            text(
                "INSERT INTO accounts (id, owner_name, kind) VALUES "
                "('00000000-0000-0000-0000-000000000001', 'System funding', 'system')"
            )
        )
    await engine.dispose()


@pytest.fixture
def server(migrated: None) -> Iterator[str]:
    asyncio.run(reset_database())
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {"ALLOWED_HOSTS": '["127.0.0.1"]', "LOG_LEVEL": "WARNING"}
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)]
    process = subprocess.Popen([*command, "--no-access-log"], cwd=ROOT, env=env)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"{url}/health/ready", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("The server did not start")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=20)


def submit(page: Page, form_id: str, **values: str) -> None:
    form = page.get_by_test_id(form_id)
    for name, value in values.items():
        form.locator(f"[name={name}]").fill(value)
    form.locator("button[type=submit]").click()


def log_in(page: Page, email: str, password: str) -> None:
    submit(page, "auth", email=email, password=password)
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()


def register(page: Page, url: str, name: str) -> str:
    email = f"{name}-{uuid.uuid4().hex[:8]}@example.com"
    page.goto(url)
    page.get_by_role("button", name="Register a new user").click()
    log_in(page, email, PASSWORD)
    return email


def create_account(page: Page, name: str) -> str:
    page.get_by_role("link", name="Create your account").click()
    submit(page, "create-account", owner_name=name)
    page.get_by_role("link", name="View", exact=True).click()
    expect(page.get_by_test_id("balance")).to_have_text("₹0.00")
    return page.get_by_test_id("account-id").inner_text()


def api(page: Page, url: str, path: str, **options):
    """Call the API with the page's own token, as a hostile client could."""
    token = page.evaluate("k => JSON.parse(sessionStorage.getItem(k)).access", SESSION)
    headers = {"Authorization": f"Bearer {token}", **options.pop("headers", {})}
    return page.request.fetch(url + path, headers=headers, **options)


def test_browser_journey(server: str) -> None:
    url = server
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        alice, bob, admin = (browser.new_context().new_page() for _ in range(3))
        problems: list[str] = []
        for page in (alice, bob, admin):
            page.on("pageerror", lambda error: problems.append(str(error)))
            page.on(
                "console",
                lambda m: "Content Security" in m.text and problems.append(m.text),
            )

        # Health, login validation and a wrong password
        alice.goto(url)
        expect(alice.get_by_test_id("connection")).to_have_text("Backend: online")
        submit(alice, "auth", email="not-an-email", password="x")
        expect(alice.get_by_role("alert")).to_contain_text("valid email")
        submit(alice, "auth", email="no@example.com", password="wrong-password")
        expect(alice.get_by_role("alert")).to_contain_text("incorrect")

        # Registration, account creation, duplicate prevention, retrieval
        alice_email = register(alice, url, "alice")
        alice_account = create_account(alice, "Alice")
        register(bob, url, "bob")
        bob_account = create_account(bob, "Bob")
        duplicate = api(
            alice, url, "/api/v1/accounts",
            method="POST", data={"owner_name": "Again", "currency": "INR"},
        )
        assert duplicate.status == 409
        alice.get_by_role("link", name="Transaction history").click()
        expect(alice.get_by_text("No transactions yet.")).to_be_visible()

        # Admin: promoted by the script, finds and funds an account
        admin_email = register(admin, url, "admin")
        subprocess.run(
            [sys.executable, "-m", "scripts.create_admin", admin_email],
            cwd=ROOT, check=True, capture_output=True,
        )
        admin.reload()
        admin.get_by_role("link", name="Admin", exact=True).click()
        submit(admin, "find-account", account=alice_account)
        submit(admin, "fund-account", amount="500.00")
        expect(admin.get_by_test_id("balance")).to_have_text("₹500.00")
        admin.get_by_role("button", name="Deactivate account").click()
        admin.get_by_role("button", name="Activate account").click()
        expect(admin.get_by_role("button", name="Deactivate account")).to_be_visible()
        admin.get_by_role("link", name="Transactions").click()
        submit(admin, "choose-account", account=alice_account)
        expect(admin.get_by_text("credit", exact=True)).to_be_visible()

        # Normal users are refused, both in the page and by the API
        bob.goto(f"{url}/#/admin")
        expect(bob.get_by_text("You need the admin role")).to_be_visible()
        refused = api(
            bob, url, f"/api/v1/admin/accounts/{bob_account}/status",
            method="PATCH", data={"status": "inactive"},
        )
        assert refused.status == 403

        # Invalid payments change nothing
        alice.goto(f"{url}/#/payments")
        submit(alice, "send-payment", to=bob_account, amount="abc")
        expect(alice.get_by_role("alert")).to_contain_text("above zero")
        submit(alice, "send-payment", to=bob_account, amount="9999.00")
        expect(alice.get_by_role("alert")).to_contain_text("Insufficient")

        # A double click sends one payment
        form = alice.get_by_test_id("send-payment")
        form.locator("[name=to]").fill(bob_account)
        form.locator("[name=amount]").fill("10.00")
        form.locator("button[type=submit]").dblclick()
        history = alice.get_by_test_id("payments")
        expect(history.get_by_role("cell", name="transfer")).to_have_count(1)

        # The server pays but the reply is lost; retrying reuses the key
        keys: list[str] = []

        def lose_reply(route) -> None:
            if route.request.method != "POST":
                return route.continue_()
            keys.append(route.request.headers["idempotency-key"])
            assert route.fetch().status == 201
            route.abort()

        alice.route("**/api/v1/payments", lose_reply)
        submit(alice, "send-payment", to=bob_account, amount="115.50")
        expect(alice.get_by_test_id("pending")).to_be_visible()
        alice.unroute("**/api/v1/payments")
        alice.reload()  # the pending payment survives a reload
        with alice.expect_request(
            lambda r: r.method == "POST" and r.url.endswith("/payments")
        ) as retried:
            alice.get_by_test_id("retry").click()
        assert retried.value.headers["idempotency-key"] == keys[0]
        expect(alice.get_by_text("No money moved twice")).to_be_visible()
        expect(history.get_by_role("cell", name="transfer")).to_have_count(2)

        # Discard removes only the saved request
        alice.route(
            "**/api/v1/payments",
            lambda r: r.abort() if r.request.method == "POST" else r.continue_(),
        )
        submit(alice, "send-payment", to=bob_account, amount="1.00")
        alice.once("dialog", lambda dialog: dialog.accept())
        alice.get_by_role("button", name="Discard").click()
        expect(alice.get_by_test_id("send-payment")).to_be_visible()
        alice.unroute("**/api/v1/payments")

        # Concurrent payments from the page: 374.50 pays exactly three of 100.00
        statuses = alice.evaluate(
            """async ([key, from, to]) => {
                const auth = {Authorization:
                    "Bearer " + JSON.parse(sessionStorage.getItem(key)).access};
                const pay = async () => {
                    const issued = await (await fetch("/api/v1/idempotency-keys",
                        {method: "POST", headers: auth})).json();
                    const reply = await fetch("/api/v1/payments", {method: "POST",
                        headers: {...auth, "Idempotency-Key": issued.key,
                            "Content-Type": "application/json"},
                        body: JSON.stringify({from_account_id: from,
                            to_account_id: to, amount: "100.00", currency: "INR"})});
                    return reply.status;
                };
                return Promise.all(Array.from({length: 6}, pay));
            }""",
            [SESSION, alice_account, bob_account],
        )
        assert sorted(statuses) == [201, 201, 201, 422, 422, 422]

        # Balances, details and paging (1 funding + 5 transfers so far)
        alice.goto(f"{url}/#/dashboard")
        expect(alice.get_by_test_id("balance")).to_have_text("₹74.50")
        bob.goto(f"{url}/#/dashboard")
        expect(bob.get_by_test_id("balance")).to_have_text("₹425.50")
        for _ in range(6):
            submit(admin_fund(admin, url, alice_account), "fund-account", amount="1")
            expect(admin.get_by_text("Payment completed").last).to_be_visible()
        alice.goto(f"{url}/#/transactions")
        ledger = alice.get_by_test_id("transactions")
        expect(ledger.get_by_text("12 total")).to_be_visible()
        ledger.get_by_role("button", name="Next").click()
        expect(ledger.locator("tbody tr")).to_have_count(2)
        ledger.get_by_role("button", name="Previous").click()
        expect(ledger.locator("tbody tr")).to_have_count(10)
        alice.goto(f"{url}/#/payments")
        history.get_by_role("link", name="Details").first.click()
        expect(alice.get_by_role("heading", name="Payment details")).to_be_visible()
        alice.get_by_role("link", name="Health").click()
        alice.get_by_role("button", name="Check again").click()
        expect(alice.get_by_text("Database: up")).to_be_visible()

        # Small screens do not scroll sideways
        alice.set_viewport_size({"width": 390, "height": 800})
        alice.goto(f"{url}/#/payments")
        expect(alice.get_by_test_id("payments").locator("table")).to_be_visible()
        assert alice.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0

        # Manual refresh, automatic refresh, then a dead session
        alice.get_by_role("button", name="Refresh session").click()
        expect(alice.get_by_text("Session refreshed")).to_be_visible()
        break_token = """([key, keepRefresh]) => {
            const s = JSON.parse(sessionStorage.getItem(key));
            s.access = "invalid.access.token";
            if (!keepRefresh) s.refresh = "x".repeat(64);
            sessionStorage.setItem(key, JSON.stringify(s));
        }"""
        alice.evaluate(break_token, [SESSION, True])
        alice.goto(f"{url}/#/accounts")
        expect(alice.get_by_role("cell", name="Alice")).to_be_visible()
        alice.evaluate(break_token, [SESSION, False])
        alice.goto(f"{url}/#/dashboard")
        expect(alice.get_by_test_id("notice")).to_contain_text("expired")

        # Log in again and log out
        log_in(alice, alice_email, PASSWORD)
        alice.get_by_role("button", name="Log out").click()
        expect(alice.get_by_role("heading", name="Ledger login")).to_be_visible()
        assert alice.evaluate("k => sessionStorage.getItem(k)", SESSION) is None

        assert problems == []
        browser.close()


def admin_fund(page: Page, url: str, account_id: str) -> Page:
    """A fresh funding form, with earlier notifications cleared."""
    page.goto(f"{url}/#/admin/{account_id}")
    page.evaluate("document.getElementById('toasts').replaceChildren()")
    expect(page.get_by_test_id("fund-account").locator("[name=amount]")).to_be_empty()
    return page
