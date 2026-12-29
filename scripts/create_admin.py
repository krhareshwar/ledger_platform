"""Promote a registered user to admin. There is deliberately no HTTP endpoint.

Usage: uv run python -m scripts.create_admin person@example.com
"""

import asyncio
import sys

from app.db.session import get_engine, get_sessionmaker
from app.domain.enums import UserRole
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import UserRepository


async def main(email: str) -> None:
    try:
        async with get_sessionmaker()() as session, session.begin():
            user = await UserRepository(session).get_by_email(email.lower())
            if user is None:
                raise SystemExit("No user with that email. Register first.")
            user.role = UserRole.ADMIN
            AuditRepository(session).record("admin.role_granted", user.id)
        print("Admin role granted.")
    finally:
        await get_engine().dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.create_admin EMAIL")
    asyncio.run(main(sys.argv[1]))
