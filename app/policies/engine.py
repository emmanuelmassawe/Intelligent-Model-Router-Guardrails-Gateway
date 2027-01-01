"""Pure, deterministic tenant-policy evaluation (LLD.md §1.4).

No I/O, no clocks, no randomness: the same inputs always yield the same
decision, which is what makes the Phase 2 acceptance property — "policy
violations are rejected before any provider call" — directly testable.

Known Phase 2 boundary: spend/rate enforcement counters are Phase 6. The
engine already requires known spend state when a monthly limit is
configured (fail closed: ``budget_state_unknown``); Phase 6 passes the
real month-to-date spend in ``RuntimeState``. Until then, tenants without
a monthly limit are unaffected.
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.policies.schemas import PolicyDecision, TenantPolicy


@dataclass(frozen=True)
class PolicyRequestContext:
    """Facts about one request that policy evaluation needs."""

    tenant_id: UUID
    requested_model: str | None  # None or "auto" = router/stub chooses
    requested_provider: str | None  # None = not (yet) determined
    request_bytes: int
    estimated_input_tokens: int


@dataclass(frozen=True)
class RuntimeState:
    """Live counters supplied by the caller (Phase 6 wires real values)."""

    month_spend_usd: Decimal | None = None  # None = unknown/not wired yet


class PolicyEngine:
    """Evaluate tenant policy for a request context."""

    def evaluate(
        self,
        context: PolicyRequestContext,
        policy: TenantPolicy,
        runtime_state: RuntimeState | None = None,
    ) -> PolicyDecision:
        state = runtime_state or RuntimeState()
        violations: list[tuple[str, str]] = []

        if context.tenant_id != policy.tenant_id:
            violations.append(
                ("tenant_mismatch", "Policy tenant does not match caller.")
            )

        if not policy.allowed_providers:
            violations.append(
                ("no_allowed_providers", "Tenant has no allowed providers.")
            )
        elif (
            context.requested_provider is not None
            and context.requested_provider not in policy.allowed_providers
        ):
            violations.append(
                ("provider_not_allowed", "Provider is not allowed for this tenant.")
            )

        blocked_providers = policy.privacy.get("blocked_providers") or []
        if (
            context.requested_provider is not None
            and context.requested_provider in blocked_providers
        ):
            violations.append(
                (
                    "privacy_restriction",
                    "Provider is restricted by tenant privacy policy.",
                )
            )

        requested_model = context.requested_model
        if (
            requested_model
            and requested_model != "auto"
            and policy.allowed_models
            and requested_model not in policy.allowed_models
        ):
            violations.append(
                ("model_not_allowed", "Model is not allowed for this tenant.")
            )

        if context.request_bytes > policy.max_request_bytes:
            violations.append(
                ("request_too_large", "Request exceeds tenant size limit.")
            )

        if context.estimated_input_tokens > policy.max_context_tokens:
            violations.append(
                ("context_too_large", "Request exceeds tenant context limit.")
            )

        if policy.monthly_spend_limit_usd is not None:
            if state.month_spend_usd is None:
                violations.append(
                    ("budget_state_unknown", "Tenant spend state is unavailable.")
                )
            elif state.month_spend_usd >= policy.monthly_spend_limit_usd:
                violations.append(
                    ("budget_exceeded", "Tenant monthly spend limit reached.")
                )

        if violations:
            return PolicyDecision.deny(
                reason=violations[0][1],
                violated_rules=tuple(rule for rule, _ in violations),
            )
        return PolicyDecision.allow()
