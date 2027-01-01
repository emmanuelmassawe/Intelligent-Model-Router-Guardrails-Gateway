"""Structured JSON logging (LLD.md §1.1, SECURITY.md T13).

Log records must never contain API keys, Authorization headers, provider
credentials, or unredacted prompts/responses. Request/trace ID correlation
is added in Phase 2 with the HTTP layer.
"""

import json
import logging
import sys
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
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
