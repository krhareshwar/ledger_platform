from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.dependencies import (
    IdempotencyKeyDep,
    PaginationDep,
    PaymentServiceDep,
    PrincipalDep,
    limit_payments,
)
from app.models.payment import Payment
from app.schemas.common import Page
from app.schemas.payment import PaymentCreate, PaymentResponse

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post(
    "",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_payments)],
)
async def create_payment(
    data: PaymentCreate,
    key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: PaymentServiceDep,
    request: Request,
    response: Response,
) -> Payment:
    result = await service.transfer(principal, data, key)
    request.state.payment_id = str(result.payment.id)
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result.payment


@router.get("", response_model=Page[PaymentResponse])
async def list_payments(
    principal: PrincipalDep, service: PaymentServiceDep, page: PaginationDep
) -> dict:
    items, total = await service.list_payments(principal, page.limit, page.offset)
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


@router.get("/{payment_id}", response_model=PaymentResponse)
async def get_payment(
    payment_id: UUID, principal: PrincipalDep, service: PaymentServiceDep
) -> Payment:
    return await service.get_payment(principal, payment_id)
