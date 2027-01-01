"""OpenAI-compatible HTTP provider adapters (Phase 5, ADR-0006).

One core adapter serves OpenAI, Gemini, Anthropic, and custom
OpenAI-compatible endpoints (all four expose an OpenAI-compatible chat
surface): subclasses differ only in default base URL, served models,
and capabilities. Differences that matter:

- Credentials and base URLs come **only** from server configuration
  (environment), never from requests. Base URLs are validated at
  construction: https required (plain http only on loopback for local
  dev), no userinfo credentials in the URL (SSRF, SECURITY.md T06).
- Unsupported parameters/models are rejected *before* any HTTP call.
- Every upstream outcome maps to the gateway error model
  (``normalize_error``/status mapping); upstream bodies and credentials
  are never leaked into exceptions or logs (only status + provider name).

Error mapping (normalized, public-safe):

| Upstream outcome | Gateway error |
|---|---|
| 200 + valid chat shape | ProviderResponse |
| 200 + malformed body/shape | ProviderError (502) |
| 400/401/403/404, other 4xx | ProviderError (502) |
| 429 | ProviderError (502) — retry/failover is Phase 6 |
| 5xx, connect/DNS/TLS failure | ProviderUnavailableError (503) |
| timeout | GatewayTimeoutError (504) |
| unsupported model/parameter (pre-call) | ProviderError (502), no HTTP call |
"""

import asyncio
import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    ProviderError,
    ProviderUnavailableError,
    UpstreamRateLimitedError,
)
from app.core.logging import get_logger
from app.core.tokens import estimate_input_tokens, estimate_tokens
from app.providers.base import (
    CapabilitySet,
    ProviderAdapter,
    ProviderRequest,
    ProviderResponse,
)
from app.providers.transport import HttpResponseData, HttpTransport, HttpxTransport

logger = get_logger(__name__)

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_base_url(base_url: str) -> str:
    """Validate a server-configured provider base URL (SSRF guard, T06).

    Raises ``ValueError`` for anything that is not a credential-free
    https URL (http allowed only on loopback for local development).
    The URL is admin-supplied server configuration — never client input.
    """
    parsed = urlparse(base_url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValueError("provider base_url must be an https URL with a host")
    if parsed.username or parsed.password:
        raise ValueError("provider base_url must not contain credentials")
    if parsed.scheme == "http" and parsed.hostname not in _LOOPBACK_HOSTS:
        raise ValueError("provider base_url must use https (http only on loopback)")
    return base_url.rstrip("/")


class OpenAICompatibleAdapter(ProviderAdapter):
    """Chat completions against one OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str | None,
        models: tuple[str, ...],
        capabilities: CapabilitySet,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.name = name
        self.capabilities = capabilities
        self._base_url = validate_base_url(base_url)
        self._api_key = api_key
        self._models = models
        self._transport: HttpTransport = transport or HttpxTransport()
        self._timeout_seconds = timeout_seconds

    @property
    def models(self) -> tuple[str, ...]:
        """Model ids this adapter can serve (catalog source, Phase 4)."""
        return self._models

    def normalize_error(self, exc: Exception) -> GatewayError:
        """Map a transport exception to the public gateway error model."""
        if isinstance(exc, GatewayError):
            return exc
        if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
            logger.warning("provider %s timed out", self.name)
            return GatewayTimeoutError()
        if isinstance(exc, httpx.HTTPError):
            logger.warning(
                "provider %s transport failure (%s)", self.name, type(exc).__name__
            )
            return ProviderUnavailableError()
        logger.warning(
            "provider %s unexpected failure (%s)", self.name, type(exc).__name__
        )
        return ProviderUnavailableError()

    def _validate_request(self, request: ProviderRequest) -> None:
        """Reject unsupported models/parameters before any HTTP call."""
        if request.model not in self._models:
            logger.warning("provider %s rejected unknown model (not served)", self.name)
            raise ProviderError()
        if request.response_format not in (None, "text", "json_object"):
            logger.warning("provider %s rejected bad response_format", self.name)
            raise ProviderError()
        if (
            request.response_format == "json_object"
            and not self.capabilities.structured_output
        ):
            logger.warning("provider %s rejected json_object (unsupported)", self.name)
            raise ProviderError()

    def _payload(self, request: ProviderRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in request.messages
            ],
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.response_format == "json_object":
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Run one chat completion; normalize every failure mode."""
        self._validate_request(request)
        url = f"{self._base_url}/chat/completions"
        try:
            raw = await asyncio.wait_for(
                self._transport.post_json(
                    url,
                    headers=self._headers(),
                    payload=self._payload(request),
                    timeout_seconds=self._timeout_seconds,
                ),
                timeout=self._timeout_seconds,
            )
        except Exception as exc:
            raise self.normalize_error(exc) from None
        return self._parse_response(raw, request)

    def _parse_response(
        self, raw: HttpResponseData, request: ProviderRequest
    ) -> ProviderResponse:
        if raw.status == 429:
            logger.warning("provider %s rate-limited upstream (429)", self.name)
            raise UpstreamRateLimitedError()
        if raw.status >= 500:
            logger.warning("provider %s upstream 5xx (%s)", self.name, raw.status)
            raise ProviderUnavailableError()
        if raw.status != 200:
            logger.warning(
                "provider %s upstream error status (%s)", self.name, raw.status
            )
            raise ProviderError()

        try:
            body: Any = json.loads(raw.text)
            choice = body["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not a string")
            finish_reason = choice.get("finish_reason") or "stop"
        except Exception:
            logger.warning("provider %s returned malformed body", self.name)
            raise ProviderError() from None

        def _count(value: object) -> int:
            if isinstance(value, bool):
                return 0
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
            return 0

        usage = body.get("usage") if isinstance(body, dict) else None
        reported_prompt = (
            _count(usage.get("prompt_tokens")) if isinstance(usage, Mapping) else 0
        )
        reported_completion = (
            _count(usage.get("completion_tokens")) if isinstance(usage, Mapping) else 0
        )
        prompt_tokens = reported_prompt or estimate_input_tokens(
            m.content for m in request.messages
        )
        completion_tokens = reported_completion or estimate_tokens(content)

        return ProviderResponse(
            content=content,
            provider=self.name,
            model=request.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=str(finish_reason),
        )


class OpenAIAdapter(OpenAICompatibleAdapter):
    """OpenAI API (api.openai.com). Models/prices are registry fixtures."""

    OPENAI_BASE_URL = "https://api.openai.com/v1"
    OPENAI_MODELS: tuple[str, ...] = ("gpt-4o-mini", "gpt-4o")

    def __init__(
        self,
        *,
        api_key: str,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        super().__init__(
            name="openai",
            base_url=self.OPENAI_BASE_URL,
            api_key=api_key,
            models=self.OPENAI_MODELS,
            capabilities=CapabilitySet(
                chat=True, structured_output=True, context_window=128000
            ),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )


class GeminiAdapter(OpenAICompatibleAdapter):
    """Gemini via its OpenAI-compatible endpoint."""

    GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
    GEMINI_MODELS: tuple[str, ...] = ("gemini-2.0-flash", "gemini-1.5-pro")

    def __init__(
        self,
        *,
        api_key: str,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        super().__init__(
            name="gemini",
            base_url=self.GEMINI_BASE_URL,
            api_key=api_key,
            models=self.GEMINI_MODELS,
            capabilities=CapabilitySet(
                chat=True, structured_output=True, context_window=1048576
            ),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )


class AnthropicAdapter(OpenAICompatibleAdapter):
    """Anthropic via its OpenAI-compatible endpoint.

    Structured output (``response_format``) is declared unsupported:
    the compatibility surface handles tools, which this gateway does not
    expose yet (ADR-0008-era scope), so JSON-mode requests are rejected
    pre-call rather than silently degraded.
    """

    ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
    ANTHROPIC_MODELS: tuple[str, ...] = (
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
    )

    def __init__(
        self,
        *,
        api_key: str,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        super().__init__(
            name="anthropic",
            base_url=self.ANTHROPIC_BASE_URL,
            api_key=api_key,
            models=self.ANTHROPIC_MODELS,
            capabilities=CapabilitySet(
                chat=True, structured_output=False, context_window=200000
            ),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )


class CustomAdapter(OpenAICompatibleAdapter):
    """Admin-configured OpenAI-compatible endpoint (server env only)."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        models: tuple[str, ...] = (),
        context_window: int | None = None,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 60.0,
    ) -> None:
        super().__init__(
            name="custom",
            base_url=base_url,
            api_key=api_key,
            models=models,
            capabilities=CapabilitySet(
                chat=True, structured_output=True, context_window=context_window
            ),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )
