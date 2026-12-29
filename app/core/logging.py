import json
import logging
import sys
from datetime import UTC, datetime

from app.core.context import request_id_var

# Only these extra fields are ever written, so secrets cannot slip in by accident.
CONTEXT_FIELDS = (
    "event",
    "user_id",
    "payment_id",
    "replayed",
    "method",
    "route",
    "status_code",
    "duration_ms",
    "error_code",
    "reason",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        for field in CONTEXT_FIELDS:
            if getattr(record, field, None) is not None:
                entry[field] = getattr(record, field)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    app_logger = logging.getLogger("app")
    app_logger.handlers = [handler]
    app_logger.setLevel(level)
