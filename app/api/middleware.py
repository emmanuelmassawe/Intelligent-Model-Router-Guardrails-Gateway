"""Request-ID middleware: honours an inbound X-Request-Id or generates one.

The ID is stored in a context variable (structured logs, error envelope)
and echoed as the ``X-Request-Id`` response header (API_SPEC.md §1/§5).
"""

from collections.abc import Iterable, MutableMapping
from typing import Any
from uuid import uuid4

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.context import request_id_var

_MAX_INCOMING_LENGTH = 128


def _incoming_request_id(scope: Scope) -> str | None:
    headers: Iterable[tuple[bytes, bytes]] = scope.get("headers", [])
    for key, value in headers:
        if key.lower() == b"x-request-id":
            candidate = value.decode("latin-1").strip()
            if candidate and len(candidate) <= _MAX_INCOMING_LENGTH:
                return candidate
            return None
    return None


class RequestIdMiddleware:
    """Pure-ASGI middleware that binds a request ID to the request context."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or f"req_{uuid4().hex}"
        token = request_id_var.set(request_id)
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id

        async def send_with_request_id(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_var.reset(token)
