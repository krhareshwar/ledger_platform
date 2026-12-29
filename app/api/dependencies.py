import logging
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import (
    AuthenticationError,
    ForbiddenError,
    InvalidIdempotencyKeyError,
    RateLimitError,
    ServiceUnavailableError,
)
from app.db.session import get_db
from app.domain.principal import Principal
from app.services.account_service import AccountService
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.services.payment_service import PaymentService

logger = logging.getLogger(__name__)

SessionDep = Annotated[AsyncSession, Depends(get_db)]
# Swagger shows this description in its "Authorize" dialog.
bearer = HTTPBearer(
    auto_error=False,
    scheme_name="AccessToken",
    description=(
        "Call POST /api/v1/auth/login, then paste only the access_token value. "
        "Do not type 'Bearer' or quotes."
    ),
)


async def get_auth_service(session: SessionDep) -> AuthService:
    return AuthService(session)


async def get_account_service(session: SessionDep) -> AccountService:
    return AccountService(session)


async def get_payment_service(session: SessionDep) -> PaymentService:
    return PaymentService(session)


async def get_idempotency_service(session: SessionDep) -> IdempotencyService:
    return IdempotencyService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
AccountServiceDep = Annotated[AccountService, Depends(get_account_service)]
PaymentServiceDep = Annotated[PaymentService, Depends(get_payment_service)]
IdempotencyServiceDep = Annotated[IdempotencyService, Depends(get_idempotency_service)]


async def get_principal(
    request: Request,
    service: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    principal = None
    # Dependencies are async: FastAPI runs plain functions in a thread pool.
    # The reason is logged for debugging. Tokens are never logged.
    if credentials is None:
        logger.info(
            "authentication_rejected", extra={"reason": "missing_or_not_bearer"}
        )
    elif any(char in credentials.credentials for char in " \"'"):
        logger.info(
            "authentication_rejected", extra={"reason": "token_has_spaces_or_quotes"}
        )
    else:
        principal = await service.authenticate(credentials.credentials)
    if principal is None:
        raise AuthenticationError
    request.state.user_id = str(principal.id)  # for the access log
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


async def require_admin(principal: PrincipalDep) -> Principal:
    if not principal.is_admin:
        raise ForbiddenError
    return principal


AdminDep = Annotated[Principal, Depends(require_admin)]


async def enforce_rate_limit(request: Request, key: str, limit: int) -> None:
    window = get_settings().rate_limit_window_seconds
    try:
        allowed = await request.app.state.rate_limiter.allow(key, limit, window)
    except Exception as exc:  # fail closed if Redis is down
        raise ServiceUnavailableError from exc
    if not allowed:
        raise RateLimitError


def client_address(request: Request) -> str:
    # Vercel overwrites this header, so clients cannot forge it there. Elsewhere
    # it is not trusted: Uvicorn handles known proxies with FORWARDED_ALLOW_IPS.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and get_settings().on_vercel:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def limit_auth(request: Request) -> None:
    client = client_address(request)
    await enforce_rate_limit(
        request, f"auth:{client}", get_settings().auth_rate_limit
    )


async def limit_payments(request: Request, principal: PrincipalDep) -> None:
    await enforce_rate_limit(
        request, f"payment:{principal.id}", get_settings().payment_rate_limit
    )


async def get_idempotency_key(
    key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Required. A UUID from POST /api/v1/idempotency-keys.",
        ),
    ] = None,
) -> str:
    try:
        canonical = str(uuid.UUID(key or ""))
    except ValueError:
        raise InvalidIdempotencyKeyError from None
    if canonical != (key or "").lower():
        raise InvalidIdempotencyKeyError
    return canonical


@dataclass(frozen=True, slots=True)
class Pagination:
    limit: int
    offset: int


async def get_pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Pagination:
    return Pagination(limit, offset)


IdempotencyKeyDep = Annotated[str, Depends(get_idempotency_key)]
PaginationDep = Annotated[Pagination, Depends(get_pagination)]
