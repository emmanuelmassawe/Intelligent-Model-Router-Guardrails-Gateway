"""Pure, deterministic tenant-policy evaluation (LLD.md §1.4).

No I/O, no clocks, no randomness: the same inputs always yield the same
decision, which is what makes the Phase 2 acceptance property — "policy
violations are rejected before any provider call" — directly testable.

Phase 6 boundary: spend/token enforcement reads live counters from
PostgreSQL usage aggregates (source of truth, ADR-0003) passed in
``RuntimeState``. Unknown state with a configured limit fails closed
(``budget_state_unknown`` / ``token_budget_state_unknown``); tenants
without limits are unaffected. Token budgets use the LLD shape
``{"period": "monthly", "max_tokens": N}``; any other shape fails closed
as ``token_budget_unsupported``.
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
    """Live counters supplied by the caller from usage aggregates (Phase 6)."""

    month_spend_usd: Decimal | None = None  # None = unknown/not wired yet
    month_tokens: int | None = None  # None = unknown/not wired yet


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

        if policy.token_budget:
            violations.extend(self._token_budget_violations(policy.token_budget, state))

        if violations:
            return PolicyDecision.deny(
                reason=violations[0][1],
                violated_rules=tuple(rule for rule, _ in violations),
            )
        return PolicyDecision.allow()

    @staticmethod
    def _token_budget_violations(
        spec: dict[str, object], state: RuntimeState
    ) -> list[tuple[str, str]]:
        """Token-budget check (LLD shape: {"period": "monthly", "max_tokens": N})."""
        period = spec.get("period", "monthly")
        max_tokens = spec.get("max_tokens")
        if (
            period != "monthly"
            or not isinstance(max_tokens, int)
            or isinstance(max_tokens, bool)
        ):
            return [
                ("token_budget_unsupported", "Tenant token budget is not supported.")
            ]
        if state.month_tokens is None:
            return [
                (
                    "token_budget_state_unknown",
                    "Tenant token-budget state is unavailable.",
                )
            ]
        if state.month_tokens >= max_tokens:
            return [("token_budget_exceeded", "Tenant token budget reached.")]
        return []
