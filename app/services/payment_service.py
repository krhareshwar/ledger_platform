"""Money movement: idempotent, atomic and safe under concurrency.

Lock order is always: idempotency key row, then account rows sorted by id.
"""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import metrics
from app.core.exceptions import (
    AccountInactiveError,
    AccountNotFoundError,
    AppError,
    BalanceLimitError,
    CurrencyMismatchError,
    ExpiredIdempotencyKeyError,
    IdempotencyConflictError,
    InsufficientFundsError,
    PaymentNotFoundError,
    SameAccountError,
    UnknownIdempotencyKeyError,
)
from app.db.session import read_only
from app.domain.enums import (
    AccountKind,
    AccountStatus,
    EntryType,
    PaymentKind,
)
from app.domain.money import CENT, MAX_MONEY, SYSTEM_ACCOUNT_ID, format_money
from app.domain.principal import Principal
from app.models.account import Account
from app.models.ledger_entry import LedgerEntry
from app.models.payment import Payment
from app.repositories.account_repository import AccountRepository
from app.repositories.audit_repository import AuditRepository
from app.repositories.idempotency_repository import IdempotencyRepository
from app.repositories.ledger_repository import LedgerRepository
from app.repositories.payment_repository import PaymentRepository
from app.schemas.admin import FundingCreate
from app.schemas.payment import PaymentCreate

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Instruction:
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal
    currency: str
    kind: PaymentKind


@dataclass(frozen=True, slots=True)
class TransferResult:
    payment: Payment
    replayed: bool


def fingerprint(order: Instruction) -> str:
    """Hash of the meaning of a request, independent of JSON formatting."""
    canonical = json.dumps(
        [
            str(order.from_account_id),
            str(order.to_account_id),
            format_money(order.amount),
            order.currency,
        ]
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_accounts(
    accounts: dict[UUID, Account], order: Instruction, principal: Principal
) -> tuple[Account, Account]:
    """Call only while both rows are locked, so these facts cannot change."""
    sender = accounts.get(order.from_account_id)
    receiver = accounts.get(order.to_account_id)
    if sender is None or receiver is None or receiver.kind != AccountKind.CUSTOMER:
        raise AccountNotFoundError
    funding = order.kind == PaymentKind.FUNDING
    # Ownership comes first, so nothing is revealed about other people's accounts.
    # Admins get no exception here: they cannot spend a user's money.
    if not funding and (
        sender.kind != AccountKind.CUSTOMER or sender.owner_user_id != principal.id
    ):
        raise AccountNotFoundError
    if any(a.status != AccountStatus.ACTIVE for a in (sender, receiver)):
        raise AccountInactiveError
    if any(a.currency != order.currency for a in (sender, receiver)):
        raise CurrencyMismatchError
    if funding:
        if sender.balance - order.amount < -MAX_MONEY:
            raise BalanceLimitError
    elif sender.balance < order.amount:
        raise InsufficientFundsError
    if receiver.balance + order.amount > MAX_MONEY:
        raise BalanceLimitError
    return sender, receiver


class PaymentService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._accounts = AccountRepository(session)
        self._payments = PaymentRepository(session)
        self._ledger = LedgerRepository(session)
        self._keys = IdempotencyRepository(session)
        self._audit = AuditRepository(session)

    async def get_payment(self, principal: Principal, payment_id: UUID) -> Payment:
        owner_id = None if principal.is_admin else principal.id
        async with read_only(self._session):
            payment = await self._payments.get_by_id(payment_id, owner_id)
        if payment is None:
            raise PaymentNotFoundError
        return payment

    async def list_payments(
        self, principal: Principal, limit: int, offset: int
    ) -> tuple[Sequence[Payment], int]:
        owner_id = None if principal.is_admin else principal.id
        async with read_only(self._session):
            items = await self._payments.list_page(owner_id, limit, offset)
            return items, await self._payments.count(owner_id)

    async def transfer(
        self, principal: Principal, data: PaymentCreate, key: str
    ) -> TransferResult:
        order = Instruction(
            data.from_account_id,
            data.to_account_id,
            data.amount.quantize(CENT),
            data.currency,
            PaymentKind.TRANSFER,
        )
        return await self._execute(principal, order, key)

    async def fund(
        self, admin: Principal, account_id: UUID, data: FundingCreate, key: str
    ) -> TransferResult:
        """Admin only (checked by the API). Recorded as debit and credit."""
        order = Instruction(
            SYSTEM_ACCOUNT_ID,
            account_id,
            data.amount.quantize(CENT),
            data.currency,
            PaymentKind.FUNDING,
        )
        return await self._execute(admin, order, key)

    async def _execute(
        self, principal: Principal, order: Instruction, key: str
    ) -> TransferResult:
        try:
            if order.from_account_id == order.to_account_id:
                raise SameAccountError
            # Commits together on exit, or rolls back on any error.
            async with self._session.begin():
                result = await self._apply(principal, order, key)
        except AppError as error:
            await self._record_rejection(principal, order, error)
            raise

        # Reached only after a successful commit.
        outcome = "replayed" if result.replayed else "completed"
        metrics.PAYMENTS.labels(outcome).inc()
        logger.info(
            "payment_completed",
            extra={
                "event": f"payment.{outcome}",
                "user_id": str(principal.id),
                "payment_id": str(result.payment.id),
                "replayed": result.replayed,
            },
        )
        return result

    async def _apply(
        self, principal: Principal, order: Instruction, key: str
    ) -> TransferResult:
        request_fingerprint = fingerprint(order)

        # 1. Lock the key. A concurrent duplicate waits here until we commit.
        record = await self._keys.lock(key, principal.id)
        if record is None:
            raise UnknownIdempotencyKeyError

        # 2. Already used: replay the stored result, or reject a different request.
        if record.payment_id is not None:
            payment = await self._payments.get_by_id(record.payment_id)
            if payment.request_fingerprint != request_fingerprint:
                raise IdempotencyConflictError
            return TransferResult(payment, replayed=True)
        if record.expires_at <= datetime.now(UTC):
            raise ExpiredIdempotencyKeyError

        # 3. Lock both accounts in id order, then check the business rules.
        accounts = await self._accounts.lock_for_update(
            [order.from_account_id, order.to_account_id]
        )
        sender, receiver = validate_accounts(accounts, order, principal)

        # 4. Create the payment, move the money and record both sides.
        payment = await self._payments.add_completed(
            idempotency_key=key,
            request_fingerprint=request_fingerprint,
            kind=order.kind,
            initiated_by_user_id=principal.id,
            from_account_id=sender.id,
            to_account_id=receiver.id,
            amount=order.amount,
            currency=order.currency,
        )
        sender.balance -= order.amount
        receiver.balance += order.amount
        await self._ledger.add(
            [
                LedgerEntry(
                    payment_id=payment.id,
                    account_id=account.id,
                    entry_type=entry_type,
                    amount=order.amount,
                )
                for account, entry_type in (
                    (sender, EntryType.DEBIT),
                    (receiver, EntryType.CREDIT),
                )
            ]
        )
        record.payment_id = payment.id
        event = (
            "admin.account_funded"
            if order.kind == PaymentKind.FUNDING
            else "payment.completed"
        )
        self._audit.record(event, principal.id, payment.id)
        return TransferResult(payment, replayed=False)

    async def _record_rejection(
        self, principal: Principal, order: Instruction, error: AppError
    ) -> None:
        """The payment transaction has rolled back, so audit in a new one."""
        metrics.PAYMENTS.labels("rejected").inc()
        conflict = isinstance(error, IdempotencyConflictError)
        try:
            async with self._session.begin():
                self._audit.record(
                    "idempotency.conflict" if conflict else "payment.rejected",
                    principal.id,
                    details={
                        "code": error.code,
                        "from_account_id": str(order.from_account_id),
                        "to_account_id": str(order.to_account_id),
                        "amount": format_money(order.amount),
                    },
                )
        except Exception:  # never hide the original rejection
            logger.exception("audit_write_failed")
