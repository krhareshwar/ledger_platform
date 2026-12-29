from fastapi import APIRouter, Depends, status

from app.api.dependencies import IdempotencyServiceDep, PrincipalDep, limit_payments
from app.models.idempotency_key import IdempotencyKey
from app.schemas.idempotency import IdempotencyKeyResponse

router = APIRouter(prefix="/idempotency-keys", tags=["idempotency"])


@router.post(
    "",
    response_model=IdempotencyKeyResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_payments)],
)
async def create_key(
    principal: PrincipalDep, service: IdempotencyServiceDep
) -> IdempotencyKey:
    return await service.create_key(principal)
