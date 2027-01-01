"""Routing engine tests (Phase 4): Layer A filters, Layer B strategies.

Uses a synthetic multi-provider catalog so ranking behaviour is fully
observable (the production catalog is stub-only until Phase 5).
"""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from app.policies.schemas import PolicyDecision, TenantPolicy
from app.providers.base import CapabilitySet
from app.routing.catalog import ModelEntry
from app.routing.engine import (
    NoCandidateError,
    RouteRequest,
    RoutingEngine,
    UnknownModelError,
)
from app.routing.schemas import Classification, RoutingDecision

CHAT = CapabilitySet(chat=True, context_window=8192)
BIG = CapabilitySet(chat=True, structured_output=True, context_window=128000)
VISION = CapabilitySet(chat=True, vision=True, context_window=32000)

CATALOG: tuple[ModelEntry, ...] = (
    ModelEntry(
        model_id="cheap-1",
        provider="cheap",
        capabilities=CHAT,
        strengths=frozenset({"general"}),
        quality_score=0.6,
        typical_latency_ms=50.0,
        input_price_per_mtok_usd=Decimal("1"),
        output_price_per_mtok_usd=Decimal("2"),
    ),
    ModelEntry(
        model_id="fast-1",
        provider="fast",
        capabilities=CHAT,
        strengths=frozenset({"general"}),
        quality_score=0.5,
        typical_latency_ms=5.0,
        input_price_per_mtok_usd=Decimal("5"),
        output_price_per_mtok_usd=Decimal("10"),
    ),
    ModelEntry(
        model_id="smart-1",
        provider="smart",
        capabilities=BIG,
        strengths=frozenset({"coding", "reasoning"}),
        quality_score=0.95,
        typical_latency_ms=200.0,
        input_price_per_mtok_usd=Decimal("30"),
        output_price_per_mtok_usd=Decimal("60"),
    ),
    ModelEntry(
        model_id="vision-1",
        provider="smart",
        capabilities=VISION,
        strengths=frozenset({"general", "analysis"}),
        quality_score=0.8,
        typical_latency_ms=80.0,
        input_price_per_mtok_usd=Decimal("10"),
        output_price_per_mtok_usd=Decimal("20"),
    ),
)


def make_policy(**overrides: Any) -> TenantPolicy:
    base: dict[str, Any] = {
        "tenant_id": uuid4(),
        "allowed_providers": frozenset({"cheap", "fast", "smart"}),
        "allowed_models": frozenset(),
        "max_request_bytes": 1_048_576,
        "max_context_tokens": 32000,
        "monthly_spend_limit_usd": None,
        "request_rate_limit": {"window_s": 60, "max_requests": 120},
        "token_budget": None,
        "privacy": {},
        "model_access": {},
    }
    base.update(overrides)
    return TenantPolicy(**base)


def route(
    *,
    pol: TenantPolicy | None = None,
    cat: str = "general",
    requested_model: str | None = None,
    strategy: str = "balanced",
    estimated_input_tokens: int = 100,
    **request_kwargs: Any,
) -> RoutingDecision:
    engine = RoutingEngine(CATALOG)
    return engine.route(
        policy=pol or make_policy(),
        policy_decision=PolicyDecision.allow(),
        classification=Classification(category=cat, complexity="low", confidence=1.0),
        request=RouteRequest(
            requested_model=requested_model,
            strategy=strategy,
            estimated_input_tokens=estimated_input_tokens,
            **request_kwargs,
        ),
    )


def test_cost_strategy_picks_cheapest() -> None:
    assert route(strategy="cost").model == "cheap-1"


def test_latency_strategy_picks_fastest() -> None:
    assert route(strategy="latency").model == "fast-1"


def test_quality_strategy_picks_best() -> None:
    assert route(strategy="quality").model == "smart-1"


def test_balanced_prefers_category_match() -> None:
    decision = route(strategy="balanced", cat="coding")
    assert decision.model == "smart-1"
    assert decision.fallbacks[-1].model == "fast-1"


def test_balanced_general_prefers_match_then_quality() -> None:
    # cheap/fast/vision match "general"; vision has the best quality of those.
    assert route(strategy="balanced", cat="general").model == "vision-1"


def test_fixed_strategy_honours_explicit_model() -> None:
    decision = route(strategy="fixed", requested_model="fast-1")
    assert decision.model == "fast-1"
    assert decision.fallbacks == ()


def test_explicit_model_restricts_candidates() -> None:
    decision = route(strategy="cost", requested_model="smart-1")
    assert decision.model == "smart-1"
    assert decision.survivor_count == 1


def test_unknown_explicit_model_raises() -> None:
    with pytest.raises(UnknownModelError):
        route(requested_model="nope-9")


def test_provider_allowlist_filters_layer_a() -> None:
    decision = route(pol=make_policy(allowed_providers=frozenset({"fast"})))
    assert decision.provider == "fast"
    assert decision.survivor_count == 1


def test_model_allowlist_filters_layer_a() -> None:
    decision = route(pol=make_policy(allowed_models=frozenset({"cheap-1", "fast-1"})))
    assert decision.model in {"cheap-1", "fast-1"}
    assert decision.survivor_count == 2


def test_privacy_blocked_provider_filtered() -> None:
    decision = route(
        pol=make_policy(privacy={"blocked_providers": ["smart"]}), strategy="quality"
    )
    assert decision.provider != "smart"
    assert all(f.provider != "smart" for f in decision.fallbacks)


def test_structured_output_capability_required() -> None:
    assert route(strategy="quality", response_format="json_object").model == "smart-1"


def test_structured_output_no_candidate_codes() -> None:
    with pytest.raises(NoCandidateError) as excinfo:
        route(requested_model="cheap-1", response_format="json_object")
    assert "capability_missing:structured_output" in excinfo.value.codes


def test_context_window_filters_layer_a() -> None:
    decision = route(estimated_input_tokens=100_000)
    assert decision.model == "smart-1"
    assert decision.survivor_count == 1


def test_vision_capability_required() -> None:
    assert route(strategy="balanced", vision_requested=True).model == "vision-1"


def test_empty_allowlist_no_candidate() -> None:
    with pytest.raises(NoCandidateError) as excinfo:
        route(pol=make_policy(allowed_providers=frozenset()))
    assert "provider_not_allowed" in excinfo.value.codes


def test_replay_determinism() -> None:
    first = route(strategy="balanced", cat="analysis")
    second = route(strategy="balanced", cat="analysis")
    assert first.model == second.model
    assert first.reason == second.reason
    assert first.fallbacks == second.fallbacks
    assert first.estimated_cost_usd == second.estimated_cost_usd
