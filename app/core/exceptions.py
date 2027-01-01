"""Domain exceptions mapped to the public error model (LLD.md §1.1/§4).

Every subclass carries the HTTP status, stable public ``code``, and error
``type`` used by ``app.api.errors``. Messages are safe to show clients:
no credentials, internal URLs, or other tenants' data.
"""

from typing import ClassVar


class GatewayError(Exception):
    """Base for all gateway-domain errors mapped to the public error model."""

    code: ClassVar[str] = "internal_error"
    http_status: ClassVar[int] = 500
    error_type: ClassVar[str] = "internal_error"
    default_message: ClassVar[str] = "Internal gateway error."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class ValidationError(GatewayError):
    """Caller-supplied request failed validation (schema/ranges/unsupported)."""

    code = "invalid_request"
    http_status = 400
    error_type = "validation_error"
    default_message = "Invalid request."


class AuthenticationError(GatewayError):
    """Authentication failed (missing/invalid credentials)."""

    code = "invalid_api_key"
    http_status = 401
    error_type = "authentication_error"
    default_message = "Invalid API key."


class MissingApiKeyError(AuthenticationError):
    """No credentials were presented at all."""

    code = "authentication_required"
    default_message = "Authentication is required."


class RevokedApiKeyError(AuthenticationError):
    """The presented key exists but has been revoked."""

    code = "api_key_revoked"
    default_message = "API key has been revoked."


class AuthorizationError(GatewayError):
    """Authenticated key lacks the scope required for this operation."""

    code = "insufficient_scope"
    http_status = 403
    error_type = "authorization_error"
    default_message = "Insufficient API key scope."


class TenantPolicyError(GatewayError):
    """Tenant policy denies this request (checked before any model call)."""

    code = "tenant_policy_denied"
    http_status = 403
    error_type = "policy_error"
    default_message = "Request violates tenant policy."


class GuardrailBlockedError(GatewayError):
    """Input/output guardrails blocked the request (enforced from Phase 3)."""

    code = "guardrail_blocked"
    http_status = 403
    error_type = "guardrail_error"
    default_message = "Guardrail blocked this request."


class ModelNotFoundError(GatewayError):
    """Requested model is not in the tenant-visible catalog."""

    code = "model_not_found"
    http_status = 404
    error_type = "not_found_error"
    default_message = "Model not found."


class RateLimitExceeded(GatewayError):
    """Per-tenant/per-key request rate limit exceeded (enforced Phase 6)."""

    code = "rate_limit_exceeded"
    http_status = 429
    error_type = "rate_limit_error"
    default_message = "Rate limit exceeded."

    def __init__(
        self, message: str | None = None, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class BudgetExceeded(GatewayError):
    """Tenant token/spend budget exhausted (enforced with Phase 6 counters)."""

    code = "budget_exceeded"
    http_status = 429
    error_type = "budget_error"
    default_message = "Budget exceeded."


class ProviderError(GatewayError):
    """A provider call failed (normalized; details never leak upstream)."""

    code = "provider_error"
    http_status = 502
    error_type = "provider_error"
    default_message = "Provider error."


class UpstreamRateLimitedError(ProviderError):
    """Upstream answered 429. Publicly identical to ProviderError (502
    ``provider_error``); the subclass exists so Phase 6 reliability can
    classify it retryable/failover-able without parsing messages."""

    default_message = "Provider error."


class DependencyUnavailableError(GatewayError):
    """A required dependency (e.g. Redis for a fail-closed check) is down."""

    code = "dependency_unavailable"
    http_status = 503
    error_type = "dependency_error"
    default_message = "A required dependency is unavailable."


class ProviderUnavailableError(GatewayError):
    """No healthy policy-compliant provider is available."""

    code = "provider_unavailable"
    http_status = 503
    error_type = "provider_error"
    default_message = "Provider unavailable."


class GatewayTimeoutError(GatewayError):
    """A provider/gateway operation timed out."""

    code = "timeout"
    http_status = 504
    error_type = "timeout_error"
    default_message = "Request timed out."


# LLD.md §1.1 names this TimeoutError; alias it without shadowing anything
# outside explicit imports of this module.
TimeoutError = GatewayTimeoutError


class DatabaseUnavailableError(GatewayError):
    """A required datastore is not configured/reachable (fail closed)."""

    code = "internal_error"
    http_status = 503
    error_type = "internal_error"
    default_message = "Database is not configured."
