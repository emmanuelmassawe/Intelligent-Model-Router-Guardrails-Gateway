"""Policy engine (LLD.md §1.4): pure and deterministic, fail closed."""

from decimal import Decimal
from uuid import UUID

from app.policies.engine import PolicyEngine, PolicyRequestContext, RuntimeState
from app.policies.schemas import PolicyDecision, TenantPolicy

TENANT = UUID(int=1)


def make_policy(**overrides: object) -> TenantPolicy:
    fields: dict[str, object] = {
        "tenant_id": TENANT,
        "allowed_providers": frozenset({"stub"}),
        "allowed_models": frozenset(),
        "max_request_bytes": 1000,
        "max_context_tokens": 100,
        "monthly_spend_limit_usd": None,
        "request_rate_limit": {"window_s": 60, "max_requests": 120},
        "token_budget": None,
        "privacy": {},
        "model_access": {},
    }
    fields.update(overrides)
    return TenantPolicy(**fields)  # type: ignore[arg-type]


def make_context(**overrides: object) -> PolicyRequestContext:
    fields: dict[str, object] = {
        "tenant_id": TENANT,
        "requested_model": "auto",
        "requested_provider": "stub",
        "request_bytes": 100,
        "estimated_input_tokens": 10,
    }
    fields.update(overrides)
    return PolicyRequestContext(**fields)  # type: ignore[arg-type]


def evaluate(
    policy: TenantPolicy,
    context: PolicyRequestContext,
    state: RuntimeState | None = None,
) -> PolicyDecision:
    return PolicyEngine().evaluate(context, policy, state)


def test_auto_request_allowed() -> None:
    decision = evaluate(make_policy(), make_context())
    assert decision.allowed
    assert decision.violated_rules == ()


def test_empty_allowed_providers_denies_everything() -> None:
    decision = evaluate(make_policy(allowed_providers=frozenset()), make_context())
    assert not decision.allowed
    assert "no_allowed_providers" in decision.violated_rules


def test_provider_not_allowed() -> None:
    decision = evaluate(make_policy(), make_context(requested_provider="openai"))
    assert not decision.allowed
    assert "provider_not_allowed" in decision.violated_rules


def test_model_allowlist_empty_means_any_model() -> None:
    decision = evaluate(make_policy(), make_context(requested_model="anything-1"))
    assert decision.allowed


def test_model_not_in_allowlist_denied() -> None:
    policy = make_policy(allowed_models=frozenset({"other-model"}))
    decision = evaluate(policy, make_context(requested_model="stub-1"))
    assert not decision.allowed
    assert "model_not_allowed" in decision.violated_rules


def test_request_too_large() -> None:
    decision = evaluate(make_policy(), make_context(request_bytes=1001))
    assert "request_too_large" in decision.violated_rules


def test_context_too_large() -> None:
    decision = evaluate(make_policy(), make_context(estimated_input_tokens=101))
    assert "context_too_large" in decision.violated_rules


def test_budget_exceeded_at_limit() -> None:
    policy = make_policy(monthly_spend_limit_usd=Decimal("10.0000"))
    decision = evaluate(
        policy, make_context(), RuntimeState(month_spend_usd=Decimal("10"))
    )
    assert "budget_exceeded" in decision.violated_rules


def test_budget_under_limit_allowed() -> None:
    policy = make_policy(monthly_spend_limit_usd=Decimal("10.0000"))
    decision = evaluate(
        policy, make_context(), RuntimeState(month_spend_usd=Decimal("1.5"))
    )
    assert decision.allowed


def test_budget_unknown_state_fails_closed() -> None:
    policy = make_policy(monthly_spend_limit_usd=Decimal("10.0000"))
    decision = evaluate(policy, make_context(), RuntimeState(month_spend_usd=None))
    assert not decision.allowed
    assert "budget_state_unknown" in decision.violated_rules


def test_privacy_blocked_provider() -> None:
    policy = make_policy(privacy={"blocked_providers": ["stub"]})
    decision = evaluate(policy, make_context())
    assert "privacy_restriction" in decision.violated_rules


def test_tenant_mismatch_denied() -> None:
    decision = evaluate(make_policy(), make_context(tenant_id=UUID(int=2)))
    assert "tenant_mismatch" in decision.violated_rules


def test_multiple_violations_collected() -> None:
    policy = make_policy(allowed_models=frozenset({"other"}))
    context = make_context(requested_model="stub-1", request_bytes=5000)
    decision = evaluate(policy, context)
    assert {"model_not_allowed", "request_too_large"} <= set(decision.violated_rules)
