"""Domain policy objects (LLD.md §1.4), converted from database rows."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.database.models import TenantPolicy as TenantPolicyRow


@dataclass(frozen=True)
class TenantPolicy:
    """Effective policy for one tenant (immutable snapshot per request)."""

    tenant_id: UUID
    # Empty = no provider may be used (fail closed).
    allowed_providers: frozenset[str]
    # Empty = every model of an allowed provider is permitted (LLD.md §1.4).
    allowed_models: frozenset[str]
    max_request_bytes: int
    max_context_tokens: int
    monthly_spend_limit_usd: Decimal | None
    request_rate_limit: dict[str, Any]
    token_budget: dict[str, Any] | None
    privacy: dict[str, Any]
    model_access: dict[str, Any]

    @classmethod
    def from_row(cls, row: TenantPolicyRow) -> "TenantPolicy":
        """Build the domain policy from its database row."""
        return cls(
            tenant_id=row.tenant_id,
            allowed_providers=frozenset(row.allowed_providers),
            allowed_models=frozenset(row.allowed_models),
            max_request_bytes=row.max_request_bytes,
            max_context_tokens=row.max_context_tokens,
            monthly_spend_limit_usd=row.monthly_spend_limit,
            request_rate_limit=dict(row.request_rate_limit),
            token_budget=dict(row.token_budget) if row.token_budget else None,
            privacy=dict(row.privacy),
            model_access=dict(row.model_access),
        )


@dataclass(frozen=True)
class PolicyDecision:
    """Outcome of a policy evaluation (persisted/audited with rule codes)."""

    allowed: bool
    reason: str
    violated_rules: tuple[str, ...] = ()

    @classmethod
    def allow(cls, reason: str = "Allowed by tenant policy.") -> "PolicyDecision":
        return cls(allowed=True, reason=reason)

    @classmethod
    def deny(cls, reason: str, violated_rules: tuple[str, ...]) -> "PolicyDecision":
        return cls(allowed=False, reason=reason, violated_rules=violated_rules)
