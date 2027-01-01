"""JSON formatter (+request_id), tokens estimator, error base, DB guard."""

import json
import logging

import pytest
from app.core.config import Settings
from app.core.context import request_id_var
from app.core.exceptions import GatewayError
from app.core.logging import JsonFormatter
from app.core.tokens import estimate_input_tokens, estimate_tokens
from app.database.session import create_engine


def make_record(
    message: str = "hello %s", args: tuple[object, ...] = ("world",)
) -> logging.LogRecord:
    return logging.LogRecord(
        name="tests.unit.test_logging",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=args,
        exc_info=None,
    )


def test_json_formatter_emits_parseable_json() -> None:
    payload = json.loads(JsonFormatter().format(make_record()))
    assert payload["level"] == "INFO"
    assert payload["message"] == "hello world"
    assert payload["logger"] == "tests.unit.test_logging"
    assert "timestamp" in payload
    assert "request_id" not in payload


def test_json_formatter_includes_request_id_when_set() -> None:
    token = request_id_var.set("req_test_123")
    try:
        payload = json.loads(JsonFormatter().format(make_record()))
    finally:
        request_id_var.reset(token)
    assert payload["request_id"] == "req_test_123"


def test_estimate_tokens() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert estimate_input_tokens(["abcd", "abcdefgh"]) == (1 + 4) + (2 + 4)


def test_gateway_error_has_stable_code_and_message() -> None:
    error = GatewayError()
    assert error.code == "internal_error"
    assert error.message == "Internal gateway error."
    assert GatewayError("custom").message == "custom"


def test_create_engine_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        create_engine(Settings())
