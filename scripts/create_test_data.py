"""Development only: a demo admin and two users, each with one funded account.

Usage: SEED_PASSWORD='choose-a-long-one' uv run python -m scripts.create_test_data
"""

import asyncio
import os
import uuid

from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.domain.enums import Currency, UserRole
from app.domain.principal import Principal
from app.models.user import User
from app.schemas.account import AccountCreate
from app.schemas.admin import FundingCreate
from app.schemas.auth import RegisterRequest
from app.services.account_service import AccountService
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.services.payment_service import PaymentService


async def main() -> None:
    password = os.environ.get("SEED_PASSWORD", "")
    if get_settings().app_env != "development":
        raise SystemExit("Refusing to seed data unless APP_ENV=development")
    if len(password) < 12:
        raise SystemExit("Set SEED_PASSWORD to at least 12 characters")

    run = uuid.uuid4().hex[:8]
    async with get_sessionmaker()() as session:
        auth = AuthService(session)

        async def register(name: str) -> User:
            email = f"{name}-{run}@example.com"
            return await auth.register(
                RegisterRequest(email=email, password=password)
            )

        admin_user = await register("admin")
        async with session.begin():
            admin_user.role = UserRole.ADMIN
        admin = Principal(admin_user.id, UserRole.ADMIN, uuid.uuid4())

        for name in ("Arun", "Priya"):
            user = await register(name.lower())
            owner = Principal(user.id, UserRole.USER, uuid.uuid4())
            account = await AccountService(session).create_account(
                owner, AccountCreate(owner_name=name, currency=Currency.INR)
            )
            key = await IdempotencyService(session).create_key(admin)
            funding = FundingCreate(amount="1000.00", currency=Currency.INR)
            await PaymentService(session).fund(admin, account.id, funding, key.key)
            print(f"{user.email}: account {account.id} funded with 1000.00")
        print(f"Demo admin email: {admin_user.email}")
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
