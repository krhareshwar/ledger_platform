"""Everything an admin may change. Admins cannot edit balances or ledger entries."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies import (
    AccountServiceDep,
    AdminDep,
    IdempotencyKeyDep,
    PaymentServiceDep,
    limit_payments,
)
from app.models.account import Account
from app.models.payment import Payment
from app.schemas.account import AccountResponse
from app.schemas.admin import AccountStatusUpdate, FundingCreate, OwnerAssignment
from app.schemas.payment import PaymentResponse

router = APIRouter(prefix="/admin/accounts", tags=["admin"])


@router.post(
    "/{account_id}/fund",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_payments)],
)
async def fund_account(
    account_id: UUID,
    data: FundingCreate,
    admin: AdminDep,
    key: IdempotencyKeyDep,
    service: PaymentServiceDep,
    response: Response,
) -> Payment:
    result = await service.fund(admin, account_id, data, key)
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result.payment


@router.patch("/{account_id}/status", response_model=AccountResponse)
async def set_status(
    account_id: UUID,
    data: AccountStatusUpdate,
    admin: AdminDep,
    service: AccountServiceDep,
) -> Account:
    return await service.set_status(admin, account_id, data.status)


@router.post("/{account_id}/owner", response_model=AccountResponse)
async def assign_owner(
    account_id: UUID,
    data: OwnerAssignment,
    admin: AdminDep,
    service: AccountServiceDep,
) -> Account:
    return await service.assign_owner(admin, account_id, data.user_id)
