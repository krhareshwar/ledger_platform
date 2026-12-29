import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException

from app.core.config import get_settings
from app.core.context import request_id_var
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)

# Lock timeout, deadlock, serialization failure, statement timeout.
RETRYABLE_SQLSTATES = {"55P03", "40P01", "40001", "57014"}
FIELD_CODES = {"amount": "INVALID_AMOUNT", "currency": "UNSUPPORTED_CURRENCY"}
# Fields that no update request may ever contain.
PROTECTED_ACCOUNT_FIELDS = {
    "id",
    "owner_user_id",
    "owner_name",
    "created_at",
    "kind",
    "currency",
    "balance",
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id_var.get(),
    }
    if details:
        error["details"] = details
    return JSONResponse({"error": error}, status_code=status_code, headers=headers)


def _respond(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    **extra: Any,
) -> JSONResponse:
    request.state.error_code = code  # picked up by the logging middleware
    return error_response(status_code, code, message, **extra)


async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    headers = None
    if exc.status_code == 401:
        headers = {"WWW-Authenticate": "Bearer"}
    elif exc.status_code == 429:
        headers = {"Retry-After": str(get_settings().rate_limit_window_seconds)}
    return _respond(request, exc.status_code, exc.code, exc.message, headers=headers)


async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    code = "INVALID_REQUEST"
    details = []
    for error in exc.errors():
        field = ".".join(str(part) for part in error["loc"])
        if error["type"] != "missing":
            code = FIELD_CODES.get(str(error["loc"][-1]), code)
        # The submitted value is deliberately left out: it may be a password.
        details.append({"field": field, "message": error["msg"]})
    message = "The request is invalid."
    if request.method == "PATCH" and any(
        error["type"] == "extra_forbidden"
        and error["loc"][-1] in PROTECTED_ACCOUNT_FIELDS
        for error in exc.errors()
    ):
        code = "IMMUTABLE_FIELD"
        message = "These account fields cannot be changed through this request."
    return _respond(request, 422, code, message, details=details)


async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return _respond(request, exc.status_code, "HTTP_ERROR", str(exc.detail))


async def handle_integrity_error(
    request: Request, exc: IntegrityError
) -> JSONResponse:
    logger.error("integrity_error", exc_info=exc)
    return _respond(
        request, 409, "DATABASE_CONFLICT", "The request conflicts with stored data."
    )


async def handle_database_error(request: Request, exc: DBAPIError) -> JSONResponse:
    logger.error("database_error", exc_info=exc)
    if getattr(exc.orig, "sqlstate", None) in RETRYABLE_SQLSTATES:
        return _respond(
            request, 503, "DATABASE_TIMEOUT", "The database is busy. Please retry."
        )
    return _respond(request, 500, "INTERNAL_ERROR", "An unexpected error occurred.")


async def handle_pool_timeout(
    request: Request, exc: PoolTimeoutError
) -> JSONResponse:
    logger.error("connection_pool_exhausted")
    return _respond(
        request, 503, "DATABASE_TIMEOUT", "The database is busy. Please retry."
    )


def register_error_handlers(app: FastAPI) -> None:
    # Anything not listed here is handled by RequestContextMiddleware.
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(IntegrityError, handle_integrity_error)
    app.add_exception_handler(DBAPIError, handle_database_error)
    app.add_exception_handler(PoolTimeoutError, handle_pool_timeout)
