from uuid import UUID

from fastapi import APIRouter, status

from app.api.dependencies import AccountServiceDep, PaginationDep, PrincipalDep
from app.models.account import Account
from app.schemas.account import AccountCreate, AccountResponse, TransactionResponse
from app.schemas.common import Page

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
async def create_account(
    data: AccountCreate, principal: PrincipalDep, service: AccountServiceDep
) -> Account:
    return await service.create_account(principal, data)


@router.get("", response_model=Page[AccountResponse])
async def list_accounts(
    principal: PrincipalDep,
    service: AccountServiceDep,
    page: PaginationDep,
    mine: bool = False,
) -> dict:
    """`mine=true` limits the list to the caller's own account, also for admins."""
    items, total = await service.list_accounts(
        principal, page.limit, page.offset, mine
    )
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/{account_id}", response_model=AccountResponse)
async def get_account(
    account_id: UUID, principal: PrincipalDep, service: AccountServiceDep
) -> Account:
    return await service.get_account(principal, account_id)


@router.get("/{account_id}/transactions", response_model=Page[TransactionResponse])
async def list_transactions(
    account_id: UUID,
    principal: PrincipalDep,
    service: AccountServiceDep,
    page: PaginationDep,
) -> dict:
    items, total = await service.list_transactions(
        principal, account_id, page.limit, page.offset
    )
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}
