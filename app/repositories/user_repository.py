from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        return await self._session.scalar(select(User).where(User.email == email))

    async def insert_if_new(self, email: str, password_hash: str) -> User | None:
        """Return None if the email is taken. Safe under concurrent registration."""
        statement = (
            insert(User)
            .values(email=email, password_hash=password_hash)
            .on_conflict_do_nothing(index_elements=[User.email])
            .returning(User)
        )
        return await self._session.scalar(statement)

    async def lock(self, user_id: UUID) -> User | None:
        """Serialise session changes (refresh, logout) for one user."""
        statement = (
            select(User)
            .where(User.id == user_id)
            .with_for_update(key_share=True)  # does not block foreign key checks
            .execution_options(populate_existing=True)
        )
        return await self._session.scalar(statement)
