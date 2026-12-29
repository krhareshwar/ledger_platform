from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import AccountKind
from app.models.account import Account

# Lists fetch plain columns: no ORM objects to build or track.
LIST_COLUMNS = (
    Account.id,
    Account.owner_user_id,
    Account.owner_name,
    Account.balance,
    Account.currency,
    Account.status,
    Account.created_at,
)


def _customer_accounts(statement: Select, owner_id: UUID | None) -> Select:
    """Hide the system account. owner_id=None means every owner (admins only)."""
    statement = statement.where(Account.kind == AccountKind.CUSTOMER)
    if owner_id is not None:
        statement = statement.where(Account.owner_user_id == owner_id)
    return statement


class AccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, account: Account) -> Account:
        self._session.add(account)
        await self._session.flush()
        return account

    async def get_by_id(self, account_id: UUID) -> Account | None:
        return await self._session.get(Account, account_id)

    async def exists_for_owner(self, owner_id: UUID) -> bool:
        """Counts inactive accounts too: status is deliberately not filtered."""
        statement = _customer_accounts(select(Account.id), owner_id).limit(1)
        return await self._session.scalar(statement) is not None

    async def list_page(
        self, owner_id: UUID | None, limit: int, offset: int
    ) -> Sequence[Row]:
        statement = (
            _customer_accounts(select(*LIST_COLUMNS), owner_id)
            .order_by(Account.created_at.desc(), Account.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).all()

    async def count(self, owner_id: UUID | None) -> int:
        statement = _customer_accounts(select(func.count(Account.id)), owner_id)
        return await self._session.scalar(statement) or 0

    async def lock_for_update(self, account_ids: Iterable[UUID]) -> dict[UUID, Account]:
        """SELECT ... FOR UPDATE in id order, so transfers cannot lock in a cycle."""
        statement = (
            select(Account)
            .where(Account.id.in_(list(account_ids)))
            .order_by(Account.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        accounts = await self._session.scalars(statement)
        return {account.id: account for account in accounts}
