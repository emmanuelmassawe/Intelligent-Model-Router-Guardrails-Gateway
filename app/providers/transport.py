"""HTTP transport seam for provider adapters (Phase 5).

Adapters depend on the ``HttpTransport`` protocol, never on httpx
directly, so contract tests inject a fake transport (no network, no
real keys). The production transport uses httpx with redirects
disabled — a 3xx from an upstream is an error, never silently followed
(SSRF hardening, SECURITY.md T06).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class HttpResponseData:
    """Normalized transport result (status/headers/body text)."""

    status: int
    headers: Mapping[str, str]
    text: str


class HttpTransport(Protocol):
    """One JSON POST → raw response. Raises httpx errors on transport failure."""

    async def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> HttpResponseData:
        """POST ``payload`` as JSON to ``url`` and return the raw response."""
        ...


class HttpxTransport:
    """Production transport: one short-lived httpx client per call.

    Connection pooling/sharing arrives with Phase 6 reliability; per-call
    clients keep Phase 5 simple and leak-free on shutdown paths.
    """

    async def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> HttpResponseData:
        async with httpx.AsyncClient(
            timeout=timeout_seconds, follow_redirects=False
        ) as client:
            response = await client.post(url, json=dict(payload), headers=dict(headers))
        return HttpResponseData(
            status=response.status_code,
            headers=dict(response.headers),
            text=response.text,
        )
