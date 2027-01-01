"""Policy-compliance suite for the router (Phase 4 acceptance gate).

Property: for every generated (catalog, policy, request) triple, the
selected model and *every* fallback must be Layer-A-valid under an
oracle predicate written independently from LLD.md §1.6 step list —
not by calling engine internals. Any violation fails the suite
(100% compliance required; EVALUATION.md §4).

Generation is seeded (random.Random(20270101)) so failures reproduce.
"""

import random
from decimal import Decimal
from uuid import uuid4

from app.policies.schemas import PolicyDecision, TenantPolicy
from app.providers.base import CapabilitySet
from app.routing.catalog import ModelEntry
from app.routing.engine import (
    NoCandidateError,
    RouteRequest,
    RoutingEngine,
    UnknownModelError,
)
from app.routing.schemas import Classification

PROVIDERS = ("p-alpha", "p-beta", "p-gamma")
CATEGORIES = ("general", "coding", "analysis", "reasoning", "translation", "writing")
STRATEGIES = ("balanced", "cost", "latency", "quality", "fixed")


def _random_catalog(rng: random.Random) -> tuple[ModelEntry, ...]:
    entries: list[ModelEntry] = []
    for index in range(rng.randint(1, 6)):
        entries.append(
            ModelEntry(
                model_id=f"m{index}-{rng.choice('abcxyz')}",
                provider=rng.choice(PROVIDERS),
                capabilities=CapabilitySet(
                    chat=rng.random() > 0.1,
                    tools=rng.random() > 0.7,
                    vision=rng.random() > 0.8,
                    structured_output=rng.random() > 0.5,
                    context_window=rng.choice([None, 2048, 8192, 128000]),
                ),
                strengths=frozenset(rng.sample(CATEGORIES, rng.randint(1, 3))),
                quality_score=round(rng.random(), 3),
                typical_latency_ms=float(rng.randint(1, 300)),
                input_price_per_mtok_usd=Decimal(rng.randint(0, 30)),
                output_price_per_mtok_usd=Decimal(rng.randint(0, 60)),
            )
        )
    return tuple(entries)


def _random_policy(rng: random.Random, catalog: tuple[ModelEntry, ...]) -> TenantPolicy:
    model_ids = [entry.model_id for entry in catalog]
    return TenantPolicy(
        tenant_id=uuid4(),
        allowed_providers=frozenset(p for p in PROVIDERS if rng.random() > 0.4),
        allowed_models=frozenset(m for m in model_ids if rng.random() > 0.6),
        max_request_bytes=1_048_576,
        max_context_tokens=32000,
        monthly_spend_limit_usd=None,
        request_rate_limit={"window_s": 60, "max_requests": 120},
        token_budget=None,
        privacy={"blocked_providers": [p for p in PROVIDERS if rng.random() > 0.8]},
        model_access={},
    )


def _oracle_survivors(
    catalog: tuple[ModelEntry, ...], policy: TenantPolicy, request: RouteRequest
) -> set[str]:
    """Independent Layer A oracle (LLD.md §1.6 steps 1-6, ADR-0005)."""
    survivors: set[str] = set()
    explicit = (
        request.requested_model
        if request.requested_model not in (None, "auto")
        else None
    )
    blocked = set(policy.privacy.get("blocked_providers") or [])
    for entry in catalog:
        if entry.provider not in policy.allowed_providers:
            continue
        if policy.allowed_models and entry.model_id not in policy.allowed_models:
            continue
        if entry.provider in blocked:
            continue
        caps = entry.capabilities
        if not caps.chat:
            continue
        if request.tools_requested and not caps.tools:
            continue
        if request.vision_requested and not caps.vision:
            continue
        if request.response_format == "json_object" and not caps.structured_output:
            continue
        if caps.context_window is not None:
            needed = request.estimated_input_tokens + (request.max_tokens or 0)
            if needed > caps.context_window:
                continue
        if explicit is not None and entry.model_id != explicit:
            continue
        survivors.add(entry.model_id)
    return survivors


def test_router_policy_compliance_property() -> None:
    rng = random.Random(20270101)
    decided = 0
    for _ in range(600):
        catalog = _random_catalog(rng)
        policy = _random_policy(rng, catalog)
        explicit_choice = rng.random()
        if explicit_choice < 0.35 and catalog:
            requested = rng.choice(catalog).model_id
        elif explicit_choice < 0.45:
            requested = "ghost-model"
        elif explicit_choice < 0.55:
            requested = "auto"
        else:
            requested = None
        request = RouteRequest(
            requested_model=requested,
            strategy=rng.choice(STRATEGIES),
            estimated_input_tokens=rng.choice([10, 500, 3000, 10000, 100000]),
            max_tokens=rng.choice([None, 256, 4096]),
            response_format=rng.choice([None, "text", "json_object"]),
            tools_requested=rng.random() > 0.85,
            vision_requested=rng.random() > 0.9,
        )
        engine = RoutingEngine(catalog)
        oracle = _oracle_survivors(catalog, policy, request)
        try:
            decision = engine.route(
                policy=policy,
                policy_decision=PolicyDecision.allow(),
                classification=Classification(
                    category=rng.choice(CATEGORIES), complexity="low", confidence=0.5
                ),
                request=request,
            )
        except UnknownModelError:
            assert requested not in {e.model_id for e in catalog}
            continue
        except NoCandidateError:
            assert oracle == set(), "engine found no candidate but oracle has survivors"
            continue

        decided += 1
        assert decision.model in oracle, "selected model violates Layer A"
        for fallback in decision.fallbacks:
            assert fallback.model in oracle, "fallback violates Layer A"
            assert decision.model != fallback.model
        assert decision.survivor_count == len(oracle)
    assert decided > 100, "property run must exercise real decisions"


def test_router_replay_is_byte_identical() -> None:
    """Same input + same config ⇒ identical decision (minus measured latency)."""
    catalog = _random_catalog(random.Random(7))
    pol = TenantPolicy(
        tenant_id=uuid4(),
        allowed_providers=frozenset(PROVIDERS),
        allowed_models=frozenset(),
        max_request_bytes=1_048_576,
        max_context_tokens=32000,
        monthly_spend_limit_usd=None,
        request_rate_limit={"window_s": 60, "max_requests": 120},
        token_budget=None,
        privacy={},
        model_access={},
    )
    request = RouteRequest(
        requested_model=None, strategy="balanced", estimated_input_tokens=250
    )
    engine = RoutingEngine(catalog)
    classification = Classification(
        category="analysis", complexity="medium", confidence=0.75
    )
    outcomes: set[tuple[str, str, str, str]] = set()
    for _ in range(5):
        try:
            decision = engine.route(
                policy=pol,
                policy_decision=PolicyDecision.allow(),
                classification=classification,
                request=request,
            )
            outcomes.add(
                (
                    decision.provider,
                    decision.model,
                    decision.reason,
                    ",".join(f.model for f in decision.fallbacks),
                )
            )
        except NoCandidateError:
            outcomes.add(("none", "", "", ""))
    assert len(outcomes) == 1
