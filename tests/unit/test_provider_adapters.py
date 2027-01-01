"""Phase 5 provider-adapter contract tests (mocked HTTP, no real keys).

Every adapter (OpenAI/Gemini/Anthropic/custom) runs through the same
scenario matrix against a fake transport: success, 429, 5xx, 401,
timeout, connect failure, malformed body/shape, redirect; plus
pre-call capability validation and SSRF base-URL guards (T06).
"""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
from app.core.exceptions import (
    GatewayTimeoutError,
    ProviderError,
    ProviderUnavailableError,
)
from app.providers.base import ProviderMessage, ProviderRequest
from app.providers.openai_compatible import (
    AnthropicAdapter,
    CustomAdapter,
    GeminiAdapter,
    OpenAIAdapter,
    validate_base_url,
)
from app.providers.transport import HttpResponseData

FAKE_KEY = "sk-test-fake-key-do-not-use-in-prod"


class FakeTransport:
    """Records calls; returns a canned response or raises a canned error."""

    def __init__(
        self,
        response: HttpResponseData | None = None,
        *,
        exc: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self._response = response
        self._exc = exc
        self._delay = delay
        self.calls: list[dict[str, Any]] = []

    async def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> HttpResponseData:
        self.calls.append(
            {"url": url, "headers": dict(headers), "payload": dict(payload)}
        )
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._exc is not None:
            raise self._exc
        assert self._response is not None
        return self._response


def ok_response(content: str = "Hello from upstream") -> HttpResponseData:
    body = {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }
    return HttpResponseData(status=200, headers={}, text=json.dumps(body))


def raw_response(status: int, text: str) -> HttpResponseData:
    return HttpResponseData(status=status, headers={}, text=text)


def request_for(model: str, **overrides: Any) -> ProviderRequest:
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": (ProviderMessage(role="user", content="Hello upstream"),),
    }
    kwargs.update(overrides)
    return ProviderRequest(**kwargs)


def make_adapters(transport: FakeTransport) -> dict[str, Any]:
    return {
        "openai": OpenAIAdapter(api_key=FAKE_KEY, transport=transport),
        "gemini": GeminiAdapter(api_key=FAKE_KEY, transport=transport),
        "anthropic": AnthropicAdapter(api_key=FAKE_KEY, transport=transport),
        "custom": CustomAdapter(
            base_url="https://custom.example.com/v1",
            api_key=FAKE_KEY,
            models=("custom-1",),
            transport=transport,
        ),
    }


FIRST_MODEL = {
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.0-flash",
    "anthropic": "claude-3-5-haiku-latest",
    "custom": "custom-1",
}

EXPECTED_HOST = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/chat/completions",
    "custom": "https://custom.example.com/v1/chat/completions",
}


@pytest.mark.parametrize("provider", ["openai", "gemini", "anthropic", "custom"])
async def test_success_contract(provider: str) -> None:
    transport = FakeTransport(ok_response())
    adapter = make_adapters(transport)[provider]
    result = await adapter.generate(
        request_for(FIRST_MODEL[provider], temperature=0.5, max_tokens=64)
    )
    assert result.content == "Hello from upstream"
    assert result.provider == provider
    assert result.model == FIRST_MODEL[provider]
    assert (result.prompt_tokens, result.completion_tokens) == (11, 7)
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert call["url"] == EXPECTED_HOST[provider]
    assert call["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    payload = call["payload"]
    assert payload["model"] == FIRST_MODEL[provider]
    assert payload["messages"] == [{"role": "user", "content": "Hello upstream"}]
    assert payload["temperature"] == 0.5
    assert payload["max_tokens"] == 64
    assert "response_format" not in payload


@pytest.mark.parametrize("provider", ["openai", "gemini", "anthropic", "custom"])
@pytest.mark.parametrize(
    ("status", "expected_type"),
    [
        (429, ProviderError),
        (500, ProviderUnavailableError),
        (503, ProviderUnavailableError),
        (401, ProviderError),
        (403, ProviderError),
        (404, ProviderError),
        (302, ProviderError),  # redirects are never followed (SSRF guard)
    ],
)
async def test_http_status_mapping(
    provider: str, status: int, expected_type: Any
) -> None:
    transport = FakeTransport(raw_response(status, '{"error": {"message": "x"}}'))
    adapter = make_adapters(transport)[provider]
    with pytest.raises(expected_type) as excinfo:
        await adapter.generate(request_for(FIRST_MODEL[provider]))
    assert FAKE_KEY not in str(excinfo.value)


@pytest.mark.parametrize("provider", ["openai", "gemini", "anthropic", "custom"])
async def test_timeout_maps_to_gateway_timeout(provider: str) -> None:
    httpx_request = httpx.Request("POST", "https://upstream.invalid/chat/completions")
    exc = httpx.ReadTimeout("timed out", request=httpx_request)
    transport = FakeTransport(exc=exc)
    adapter = make_adapters(transport)[provider]
    with pytest.raises(GatewayTimeoutError):
        await adapter.generate(request_for(FIRST_MODEL[provider]))


async def test_slow_transport_times_out_via_wait_for() -> None:
    transport = FakeTransport(ok_response(), delay=10.0)
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport, timeout_seconds=0.05)
    with pytest.raises(GatewayTimeoutError):
        await adapter.generate(request_for("gpt-4o-mini"))


async def test_connect_failure_maps_to_unavailable() -> None:
    httpx_request = httpx.Request("POST", "https://upstream.invalid/chat/completions")
    exc = httpx.ConnectError("refused", request=httpx_request)
    transport = FakeTransport(exc=exc)
    adapter = GeminiAdapter(api_key=FAKE_KEY, transport=transport)
    with pytest.raises(ProviderUnavailableError):
        await adapter.generate(request_for("gemini-2.0-flash"))


@pytest.mark.parametrize(
    "body",
    [
        "not json at all",
        "{}",
        '{"choices": []}',
        '{"choices": [{"message": {"content": 42}}]}',
        '{"choices": [{"text": "old shape"}]}',
    ],
)
async def test_malformed_bodies_map_to_provider_error(body: str) -> None:
    transport = FakeTransport(raw_response(200, body))
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    with pytest.raises(ProviderError):
        await adapter.generate(request_for("gpt-4o-mini"))


async def test_missing_usage_falls_back_to_estimates() -> None:
    body = {"choices": [{"message": {"content": "estimated usage"}}]}
    transport = FakeTransport(raw_response(200, json.dumps(body)))
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    result = await adapter.generate(request_for("gpt-4o-mini"))
    assert result.content == "estimated usage"
    assert result.prompt_tokens > 0
    assert result.completion_tokens > 0


# --- Pre-call capability validation (no HTTP call allowed) --------------------


async def test_unknown_model_rejected_before_call() -> None:
    transport = FakeTransport(ok_response())
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    with pytest.raises(ProviderError):
        await adapter.generate(request_for("gpt-99-turbo"))
    assert transport.calls == []


async def test_json_object_rejected_when_unsupported() -> None:
    transport = FakeTransport(ok_response())
    adapter = AnthropicAdapter(api_key=FAKE_KEY, transport=transport)
    with pytest.raises(ProviderError):
        await adapter.generate(
            request_for("claude-3-5-haiku-latest", response_format="json_object")
        )
    assert transport.calls == []


async def test_json_object_forwarded_when_supported() -> None:
    transport = FakeTransport(ok_response("{}"))
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    await adapter.generate(request_for("gpt-4o-mini", response_format="json_object"))
    assert transport.calls[0]["payload"]["response_format"] == {"type": "json_object"}


async def test_bad_response_format_rejected_before_call() -> None:
    transport = FakeTransport(ok_response())
    adapter = OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    with pytest.raises(ProviderError):
        await adapter.generate(request_for("gpt-4o-mini", response_format="yaml"))
    assert transport.calls == []


# --- SSRF: base URL validation (T06) ------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/v1",  # plain http off-loopback
        "http://169.254.169.254/latest/meta-data",  # cloud metadata shape
        "ftp://example.com/v1",
        "https://user:pass@example.com/v1",  # credentials in URL
        "example.com/v1",  # no scheme/host
        "",
    ],
)
def test_validate_base_url_rejects_unsafe(url: str) -> None:
    with pytest.raises(ValueError):
        validate_base_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1",
        "https://custom.example.com:8443/v1/",
        "http://127.0.0.1:11434/v1",  # loopback dev endpoints allowed
        "http://localhost:8080/v1",
    ],
)
def test_validate_base_url_accepts_safe(url: str) -> None:
    assert validate_base_url(url) == url.rstrip("/")


def test_custom_adapter_rejects_unsafe_base_url_at_construction() -> None:
    with pytest.raises(ValueError):
        CustomAdapter(base_url="http://10.0.0.5:8000/v1", models=("m1",))
