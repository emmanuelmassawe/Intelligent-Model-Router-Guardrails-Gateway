"""Public error model (API_SPEC.md §4, LLD.md §4).

Every error is the same envelope with a stable machine-readable ``code``.
Messages are normalized and never contain credentials, internal URLs,
stack traces, validation payloads, or other tenants' data.
"""

from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id
from app.core.exceptions import GatewayError, RateLimitExceeded
from app.core.logging import get_logger

logger = get_logger(__name__)

_HTTP_CODE_MAP: dict[int, tuple[str, str]] = {
    400: ("invalid_request", "Invalid request."),
    401: ("authentication_required", "Authentication is required."),
    403: ("tenant_policy_denied", "Request violates tenant policy."),
    404: ("not_found", "Resource not found."),
    405: ("invalid_request", "Method not allowed."),
    429: ("rate_limit_exceeded", "Rate limit exceeded."),
}


def _request_id(request: Request) -> str:
    return get_request_id() or str(request.state._state.get("request_id", "unknown"))


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    error_type: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = {
        "error": {
            "code": code,
            "message": message,
            "type": error_type,
            "request_id": _request_id(request),
        }
    }
    return JSONResponse(status_code=status_code, content=body, headers=headers)


async def gateway_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Map domain exceptions to their public envelope."""
    domain_exc = cast(GatewayError, exc)
    logger.warning("Gateway domain error code=%s", domain_exc.code)
    headers: dict[str, str] | None = None
    if isinstance(domain_exc, RateLimitExceeded) and domain_exc.retry_after is not None:
        headers = {"Retry-After": str(domain_exc.retry_after)}
    return _error_response(
        request,
        status_code=domain_exc.http_status,
        code=domain_exc.code,
        message=domain_exc.message,
        error_type=domain_exc.error_type,
        headers=headers,
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Schema validation failures: generic message, details stay server-side."""
    logger.warning("Request validation failed")
    return _error_response(
        request,
        status_code=400,
        code="invalid_request",
        message="Invalid request.",
        error_type="validation_error",
    )


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    http_exc = cast(StarletteHTTPException, exc)
    code, message = _HTTP_CODE_MAP.get(
        http_exc.status_code, ("internal_error", "Internal gateway error.")
    )
    headers = dict(http_exc.headers) if http_exc.headers else None
    return _error_response(
        request,
        status_code=http_exc.status_code,
        code=code,
        message=message,
        error_type="http_error",
        headers=headers,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled gateway error")
    return _error_response(
        request,
        status_code=500,
        code="internal_error",
        message="Internal gateway error.",
        error_type="internal_error",
    )


def register_error_handlers(app: FastAPI) -> None:
    """Register all public error handlers on the application."""
    app.add_exception_handler(GatewayError, gateway_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
