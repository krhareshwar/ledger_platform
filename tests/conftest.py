"""Fixtures. Tests commit real transactions in a dedicated PostgreSQL database."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[1]
_file_values = dotenv_values(ROOT / ".env")


def _setting(name: str) -> str | None:
    return os.environ.get(name) or _file_values.get(name)


def _safe_test_url() -> str:
    """Refuse to run against anything that might be the development database."""
    url = _setting("TEST_DATABASE_URL")
    if not url:
        raise pytest.UsageError("TEST_DATABASE_URL is not set")
    name = make_url(url).database or ""
    dev_url = _setting("DATABASE_URL")
    if not name.endswith("_test") or (dev_url and make_url(dev_url).database == name):
        raise pytest.UsageError(
            "The test database must end in '_test' and differ from the dev database"
        )
    return url


TEST_URL = _safe_test_url()
# Set before importing the app, so nothing can reach the development database.
os.environ["DATABASE_URL"] = TEST_URL
os.environ.update(
    {
        "APP_ENV": "test",
        "JWT_SECRET": "test-only-secret-not-used-anywhere-else-0123456789",
        "ALLOWED_HOSTS": '["test"]',
        "CORS_ORIGINS": "[]",
        "REDIS_URL": "",  # use the in-memory limiter
        "MIGRATION_DATABASE_URL": "",  # never migrate anything but the test database
        "VERCEL": "",
        "METRICS_TOKEN": "",
        "AUTH_RATE_LIMIT": "1000",
        "PAYMENT_RATE_LIMIT": "1000",
    }
)

from app.core.rate_limit import MemoryRateLimiter
from app.core.security import create_access_token
from app.db.session import build_engine, get_db
from app.domain.money import SYSTEM_ACCOUNT_ID
from app.main import app
from app.models import Account, RefreshToken, User

PASSWORD = "correct-horse-battery"


@dataclass(frozen=True)
class TestUser:
    __test__ = False  # not a test class

    id: uuid.UUID
    email: str
    access_token: str
    refresh_token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}


def alembic_config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", TEST_URL.replace("%", "%%"))
    return config


async def _empty_test_database() -> None:
    """Old test rows could break the rules a new migration checks for."""
    engine = build_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as connection:
        if await connection.scalar(text("SELECT to_regclass('accounts') IS NOT NULL")):
            await connection.execute(text("TRUNCATE accounts CASCADE"))
    await engine.dispose()


@pytest.fixture(scope="session")
def migrated() -> None:
    asyncio.run(_empty_test_database())
    command.upgrade(alembic_config(), "head")


class Database:
    def __init__(self) -> None:
        # NullPool: each session gets its own connection, giving real concurrency.
        self.engine = build_engine(TEST_URL, poolclass=NullPool)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.default_owner: uuid.UUID | None = None

    async def add_account(
        self,
        balance: str = "0.00",
        status: str = "active",
        owner: uuid.UUID | None = None,
    ) -> uuid.UUID:
        # Direct seeding is a test shortcut; the API funds through the ledger.
        # One account per user: the first goes to the logged-in user (if any),
        # every later one gets a new owner.
        if owner is None:
            default = self.default_owner
            free = default is not None and not await self.has_account(default)
            owner = default if free else await self.add_user()
        account = Account(
            owner_name="Test",
            owner_user_id=owner,
            balance=Decimal(balance),
            status=status,
        )
        async with self.sessions.begin() as session:
            session.add(account)
        return account.id

    async def add_user(self) -> uuid.UUID:
        """A user who only needs to exist; this password hash never verifies."""
        user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="!")
        async with self.sessions.begin() as session:
            session.add(user)
        return user.id

    async def has_account(self, user_id: uuid.UUID) -> bool:
        statement = select(Account.id).where(Account.owner_user_id == user_id)
        async with self.sessions() as session:
            return await session.scalar(statement.limit(1)) is not None

    async def headers_for(self, account_id: uuid.UUID) -> dict[str, str]:
        """Log in as the owner of an account."""
        family_id = uuid.uuid4()
        async with self.sessions.begin() as session:
            account = await session.get(Account, account_id)
            session.add(
                RefreshToken(
                    user_id=account.owner_user_id,
                    family_id=family_id,
                    token_hash=uuid.uuid4().hex * 2,
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
        token = create_access_token(account.owner_user_id, family_id)
        return {"Authorization": f"Bearer {token}"}

    async def set_balance(self, account_id: str, balance: str) -> None:
        async with self.sessions.begin() as session:
            account = await session.get(Account, uuid.UUID(account_id))
            account.balance = Decimal(balance)

    async def balance(self, account_id: uuid.UUID) -> Decimal:
        async with self.sessions() as session:
            account = await session.get(Account, account_id)
            assert account is not None
            return account.balance

    async def count(self, model: type) -> int:
        statement = select(func.count()).select_from(model)
        if model is Account:
            statement = statement.where(Account.kind == "customer")
        async with self.sessions() as session:
            return await session.scalar(statement) or 0

    async def set_role(self, user_id: uuid.UUID, role: str) -> None:
        async with self.sessions.begin() as session:
            user = await session.get(User, user_id)
            assert user is not None
            user.role = role

    async def rows(self, model: type) -> list:
        async with self.sessions() as session:
            return list(await session.scalars(select(model)))

    async def run_while_locked(
        self,
        ids: list[uuid.UUID],
        *requests: Awaitable[Response],
        model: type = Account,
    ) -> list[Response]:
        """Force overlap: hold row locks until every request is waiting on one."""
        waiting = text(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() AND wait_event_type = 'Lock'"
        )
        async with self.sessions.begin() as holder:
            await holder.execute(
                select(model).where(model.id.in_(ids)).with_for_update()
            )
            tasks = [asyncio.ensure_future(request) for request in requests]
            async with asyncio.timeout(4):
                while True:
                    async with self.engine.connect() as probe:
                        if await probe.scalar(waiting) >= len(tasks):
                            break
                    await asyncio.sleep(0.02)
        return await asyncio.gather(*tasks)


@pytest_asyncio.fixture
async def db(migrated: None) -> AsyncIterator[Database]:
    database = Database()
    async with database.engine.begin() as connection:
        # TRUNCATE does not fire the row-level immutability trigger.
        await connection.execute(
            text(
                "TRUNCATE audit_logs, idempotency_keys, ledger_entries, payments, "
                "accounts, refresh_tokens, users CASCADE"
            )
        )
        await connection.execute(
            text(
                "INSERT INTO accounts (id, owner_name, kind) "
                "VALUES (:id, 'System funding', 'system')"
            ),
            {"id": SYSTEM_ACCOUNT_ID},
        )
    yield database
    await database.engine.dispose()


def session_override(sessions: async_sessionmaker):
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    return override_get_db


@pytest_asyncio.fixture
async def anonymous(db: Database) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[get_db] = session_override(db.sessions)
    app.state.rate_limiter = MemoryRateLimiter()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(anonymous: AsyncClient):
    async def _make_user() -> TestUser:
        email = f"user-{uuid.uuid4().hex[:12]}@example.com"
        body = {"email": email, "password": PASSWORD}
        created = await anonymous.post("/api/v1/auth/register", json=body)
        assert created.status_code == 201, created.text
        tokens = (await anonymous.post("/api/v1/auth/login", json=body)).json()
        return TestUser(
            uuid.UUID(created.json()["id"]),
            email,
            tokens["access_token"],
            tokens["refresh_token"],
        )

    return _make_user


@pytest_asyncio.fixture
async def alice(make_user, db: Database) -> TestUser:
    user = await make_user()
    db.default_owner = user.id
    return user


@pytest.fixture
def client(anonymous: AsyncClient, alice: TestUser) -> AsyncClient:
    """Authenticated as alice unless a request passes its own headers."""
    anonymous.headers.update(alice.headers)
    return anonymous


@pytest.fixture
def new_key(client: AsyncClient):
    async def _new_key(headers: dict[str, str] | None = None) -> str:
        response = await client.post("/api/v1/idempotency-keys", headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["key"]

    return _new_key


@pytest.fixture
def pay(client: AsyncClient, new_key):
    async def _pay(
        sender: uuid.UUID,
        receiver: uuid.UUID,
        amount: object = "25.00",
        key: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        if key is None:
            key = await new_key(headers)
        return await client.post(
            "/api/v1/payments",
            headers={**(headers or {}), "Idempotency-Key": key},
            json={
                "from_account_id": str(sender),
                "to_account_id": str(receiver),
                "amount": amount,
                "currency": "INR",
            },
        )

    return _pay
