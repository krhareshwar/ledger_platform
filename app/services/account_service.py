from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AccountAlreadyExistsError,
    AccountAlreadyOwnedError,
    AccountNotFoundError,
    UserNotFoundError,
)
from app.db.session import read_only
from app.domain.enums import AccountKind, AccountStatus
from app.domain.money import ZERO
from app.domain.principal import Principal
from app.models.account import Account
from app.repositories.account_repository import AccountRepository
from app.repositories.audit_repository import AuditRepository
from app.repositories.ledger_repository import LedgerRepository
from app.repositories.user_repository import UserRepository
from app.schemas.account import AccountCreate

# The unique index from migration 0005.
ONE_ACCOUNT_INDEX = "uq_accounts_one_customer_per_owner"


class AccountService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._accounts = AccountRepository(session)
        self._ledger = LedgerRepository(session)
        self._users = UserRepository(session)
        self._audit = AuditRepository(session)

    async def create_account(
        self, principal: Principal, data: AccountCreate
    ) -> Account:
        account = Account(
            owner_user_id=principal.id,
            owner_name=data.owner_name,
            currency=data.currency,
            balance=ZERO,
            status=AccountStatus.ACTIVE,
        )
        try:
            async with self._session.begin():
                # Locking the user row makes concurrent creations take turns.
                await self._users.lock(principal.id)
                if await self._accounts.exists_for_owner(principal.id):
                    raise AccountAlreadyExistsError
                await self._accounts.create(account)
                self._audit.record(
                    "account.created",
                    principal.id,
                    details={"account_id": str(account.id)},
                )
        except IntegrityError as error:
            # The database index is the final guarantee.
            if ONE_ACCOUNT_INDEX in str(error.orig):
                raise AccountAlreadyExistsError from error
            raise
        return account

    async def get_account(self, principal: Principal, account_id: UUID) -> Account:
        async with read_only(self._session):
            return await self._find_visible(principal, account_id)

    async def _find_visible(self, principal: Principal, account_id: UUID) -> Account:
        """Other users' accounts look missing, so ids cannot be probed."""
        account = await self._accounts.get_by_id(account_id)
        if (
            account is None
            or account.kind != AccountKind.CUSTOMER
            or not (principal.is_admin or account.owner_user_id == principal.id)
        ):
            raise AccountNotFoundError
        return account

    async def list_accounts(
        self, principal: Principal, limit: int, offset: int, mine: bool = False
    ) -> tuple[Sequence[Row], int]:
        owner_id = None if principal.is_admin and not mine else principal.id
        async with read_only(self._session):
            items = await self._accounts.list_page(owner_id, limit, offset)
            return items, await self._accounts.count(owner_id)

    async def list_transactions(
        self, principal: Principal, account_id: UUID, limit: int, offset: int
    ) -> tuple[Sequence[Row], int]:
        async with read_only(self._session):
            await self._find_visible(principal, account_id)
            items = await self._ledger.list_for_account(account_id, limit, offset)
            return items, await self._ledger.count_for_account(account_id)

    # Admin operations. The API layer checks the role before calling these.

    async def set_status(
        self, admin: Principal, account_id: UUID, status: AccountStatus
    ) -> Account:
        async with self._session.begin():
            account = await self._lock_customer_account(account_id)
            account.status = status
            self._audit.record(
                "admin.account_status_changed",
                admin.id,
                details={"account_id": str(account_id), "status": status},
            )
        return account

    async def assign_owner(
        self, admin: Principal, account_id: UUID, user_id: UUID
    ) -> Account:
        """Give a legacy, unowned account its permanent owner.

        Unowned accounts can exist only before migration 0005.
        """
        async with self._session.begin():
            # Same lock order as create_account: user first, then account.
            user = await self._users.lock(user_id)
            account = await self._lock_customer_account(account_id)
            if account.owner_user_id is not None:
                raise AccountAlreadyOwnedError
            if user is None:
                raise UserNotFoundError
            if await self._accounts.exists_for_owner(user_id):
                raise AccountAlreadyExistsError
            account.owner_user_id = user_id
            self._audit.record(
                "admin.owner_assigned",
                admin.id,
                details={"account_id": str(account_id), "owner": str(user_id)},
            )
        return account

    async def _lock_customer_account(self, account_id: UUID) -> Account:
        account = (await self._accounts.lock_for_update([account_id])).get(account_id)
        if account is None or account.kind != AccountKind.CUSTOMER:
            raise AccountNotFoundError
        return account
