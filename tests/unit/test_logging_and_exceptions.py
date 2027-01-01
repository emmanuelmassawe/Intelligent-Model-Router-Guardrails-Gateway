"""JSON log formatter, error base, and DB factory guard (foundation)."""

import json
import logging

import pytest
from app.core.config import Settings
from app.core.exceptions import GatewayError
from app.core.logging import JsonFormatter
from app.database.session import create_engine


def test_json_formatter_emits_parseable_json() -> None:
    record = logging.LogRecord(
        name="tests.unit.test_logging",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["message"] == "hello world"
    assert payload["logger"] == "tests.unit.test_logging"
    assert "timestamp" in payload


def test_gateway_error_has_stable_code_and_message() -> None:
    error = GatewayError()
    assert error.code == "internal_error"
    assert error.message == "Internal gateway error."
    assert GatewayError("custom").message == "custom"


def test_create_engine_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        create_engine(Settings())
