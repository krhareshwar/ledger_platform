import hashlib

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.dependencies import (
    AuthServiceDep,
    PrincipalDep,
    enforce_rate_limit,
    limit_auth,
)
from app.core.config import get_settings
from app.models.user import User
from app.schemas.auth import (
    Credentials,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])
limited = [Depends(limit_auth)]


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=limited,
)
async def register(data: RegisterRequest, service: AuthServiceDep) -> User:
    return await service.register(data)


@router.post("/login", response_model=TokenResponse, dependencies=limited)
async def login(
    data: Credentials, request: Request, service: AuthServiceDep
) -> TokenResponse:
    # Also limit per email, to slow guessing from many addresses.
    email_key = hashlib.sha256(data.email.encode()).hexdigest()
    await enforce_rate_limit(
        request, f"login:{email_key}", get_settings().auth_rate_limit
    )
    return await service.login(data)


@router.post("/refresh", response_model=TokenResponse, dependencies=limited)
async def refresh(data: RefreshRequest, service: AuthServiceDep) -> TokenResponse:
    return await service.refresh(data.refresh_token.get_secret_value())


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=limited)
async def logout(data: RefreshRequest, service: AuthServiceDep) -> Response:
    await service.logout(data.refresh_token.get_secret_value())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserResponse)
async def me(principal: PrincipalDep, service: AuthServiceDep) -> User:
    return await service.get_user(principal.id)
