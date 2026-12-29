from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Row, Select, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import AccountKind, PaymentStatus
from app.models.account import Account
from app.models.payment import Payment

# Only what PaymentResponse needs; the key and fingerprint stay in the database.
LIST_COLUMNS = (
    Payment.id,
    Payment.kind,
    Payment.from_account_id,
    Payment.to_account_id,
    Payment.amount,
    Payment.currency,
    Payment.status,
    Payment.created_at,
    Payment.completed_at,
)


def _visible_to(statement: Select, owner_id: UUID | None) -> Select:
    """owner_id=None means no restriction (admins only)."""
    if owner_id is None:
        return statement
    # A user has at most one account (migration 0005), so compare against it
    # directly. PostgreSQL can then use both account indexes, not a full scan.
    own = (
        select(Account.id)
        .where(Account.owner_user_id == owner_id, Account.kind == AccountKind.CUSTOMER)
        .scalar_subquery()
    )
    return statement.where(
        or_(Payment.from_account_id == own, Payment.to_account_id == own)
    )


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_completed(self, **values: Any) -> Payment:
        """One INSERT ... RETURNING: no later UPDATE or SELECT is needed.

        The row stays invisible to other transactions until the commit.
        """
        statement = (
            insert(Payment)
            .values(status=PaymentStatus.COMPLETED, completed_at=func.now(), **values)
            .returning(Payment)
        )
        return await self._session.scalar(statement)

    async def get_by_id(
        self, payment_id: UUID, owner_id: UUID | None = None
    ) -> Payment | None:
        statement = select(Payment).where(Payment.id == payment_id)
        return await self._session.scalar(_visible_to(statement, owner_id))

    async def list_page(
        self, owner_id: UUID | None, limit: int, offset: int
    ) -> Sequence[Row]:
        statement = (
            _visible_to(select(*LIST_COLUMNS), owner_id)
            .order_by(Payment.created_at.desc(), Payment.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).all()

    async def count(self, owner_id: UUID | None) -> int:
        statement = _visible_to(select(func.count(Payment.id)), owner_id)
        return await self._session.scalar(statement) or 0
