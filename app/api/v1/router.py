from fastapi import APIRouter

from app.api.v1 import accounts, admin, auth, idempotency, payments
from app.schemas.common import ErrorResponse

ERROR_STATUSES = (400, 401, 403, 404, 409, 422, 429, 503)

router = APIRouter(
    prefix="/api/v1",
    responses={code: {"model": ErrorResponse} for code in ERROR_STATUSES},
)
for module in (auth, accounts, idempotency, payments, admin):
    router.include_router(module.router)
