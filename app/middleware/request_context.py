"""Pure ASGI middleware: request id, logging, metrics, headers, last-resort errors."""

import logging
import re
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import metrics
from app.core.context import request_id_var
from app.core.error_handlers import error_response
from app.web import CONTENT_SECURITY_POLICY, is_frontend_path

logger = logging.getLogger("app.request")

SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
# Static files may be cached but must be revalidated, so updates show at once.
FRONTEND_HEADERS = {
    "Cache-Control": "no-cache",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
}


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get("x-request-id", "")
        request_id = (
            incoming if SAFE_REQUEST_ID.fullmatch(incoming) else str(uuid.uuid4())
        )
        token = request_id_var.set(request_id)
        state = scope.setdefault("state", {})  # shared with request.state
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code, response_started = message["status"], True
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
                if is_frontend_path(scope["path"]):
                    for name, value in FRONTEND_HEADERS.items():
                        headers[name] = value
                if self.hsts:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception as exc:
            logger.error("unhandled_error", exc_info=exc)
            if response_started:
                raise
            # OSError and TimeoutError here mean a dependency cannot be reached.
            unavailable = isinstance(exc, OSError | TimeoutError)
            code = "SERVICE_UNAVAILABLE" if unavailable else "INTERNAL_ERROR"
            state["error_code"] = code
            response = error_response(
                503 if unavailable else 500,
                code,
                "An unexpected error occurred.",
            )
            await response(scope, receive, send_with_headers)
        finally:
            self._record(scope, state, status_code, time.perf_counter() - started)
            request_id_var.reset(token)

    @staticmethod
    def _record(scope: Scope, state: dict, status_code: int, seconds: float) -> None:
        # The endpoint name is a small fixed set; raw URLs would explode metrics.
        route = getattr(scope.get("route"), "name", "unmatched")
        method = scope["method"]
        if method not in {"GET", "POST", "PATCH", "OPTIONS", "HEAD", "PUT", "DELETE"}:
            method = "OTHER"
        metrics.REQUESTS.labels(method, route, str(status_code)).inc()
        metrics.LATENCY.labels(method, route).observe(seconds)
        if code := state.get("error_code"):
            metrics.ERRORS.labels(code).inc()
        logger.info(
            "request_completed",
            extra={
                "event": "http.request",
                "method": method,
                "route": route,
                "status_code": status_code,
                "duration_ms": round(seconds * 1000, 2),
                "error_code": state.get("error_code"),
                "user_id": state.get("user_id"),
                "payment_id": state.get("payment_id"),
            },
        )
