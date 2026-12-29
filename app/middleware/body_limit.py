from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.error_handlers import error_response


class BodyLimitMiddleware:
    """Read the body up front, stopping as soon as it exceeds the limit.

    Request bodies in this API are tiny JSON documents, so buffering is cheap.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            more_body = message.get("more_body", False)
            if len(body) > self.max_bytes:
                scope.setdefault("state", {})["error_code"] = "PAYLOAD_TOO_LARGE"
                response = error_response(
                    413, "PAYLOAD_TOO_LARGE", "The request body is too large."
                )
                await response(scope, receive, send)
                return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)
