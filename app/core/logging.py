"""Structured JSON logging (LLD.md §1.1, SECURITY.md T13).

Log records must never contain API keys, Authorization headers, provider
credentials, or unredacted prompts/responses. The current request ID (set
by the request-id middleware) is attached when present.
"""

import json
import logging
import sys
from datetime import UTC, datetime

from app.core.context import get_request_id


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = get_request_id()
        if request_id:
            payload["request_id"] = request_id
        exc_info = record.exc_info
        if exc_info and exc_info[0] is not None:
            payload["exc_info"] = self.formatException(exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure the root logger to emit JSON to stdout exactly once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())


def get_logger(name: str) -> logging.Logger:
    """Return a module logger (use the safe helpers here, never print())."""
    return logging.getLogger(name)
