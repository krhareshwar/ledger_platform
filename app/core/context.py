from contextvars import ContextVar

# Set once per request by the middleware, read by logs, errors and audit events.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
