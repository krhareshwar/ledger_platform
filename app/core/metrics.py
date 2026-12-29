"""Prometheus metrics. Labels use small fixed sets, never user or payment ids."""

from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["method", "route", "status"]
)
ERRORS = Counter("http_errors_total", "Error responses", ["code"])
LATENCY = Histogram(
    "http_request_duration_seconds", "Request latency", ["method", "route"]
)
PAYMENTS = Counter("payments_total", "Payment attempts", ["outcome"])
DB_CONNECTIONS_IN_USE = Gauge("db_pool_connections_in_use", "Checked-out connections")
