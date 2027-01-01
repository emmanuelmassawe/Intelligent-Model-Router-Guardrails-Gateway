"""Hybrid routing engine: Layer A filters, Layer B ranks (Phase 4).

Layer A (mandatory, deterministic) reduces the catalog to survivors
that satisfy tenant policy, capability, context, and privacy rules.
Layer B ranks survivors by the requested strategy using the rules
classifier's category. Layer B can never override Layer A (ADR-0005).

Ranking keys always end in ``model_id`` so ties break identically on
every run; the only measured field is ``routing_latency_ms``.
"""

import time
from dataclasses import dataclass
from decimal import Decimal

from app.policies.schemas import PolicyDecision, TenantPolicy
from app.routing.catalog import ModelEntry, find_model
from app.routing.schemas import (
    Classification,
    FallbackCandidate,
    RoutingDecision,
)

DEFAULT_COMPLETION_ESTIMATE_TOKENS = 1024


class UnknownModelError(Exception):
    """Explicitly requested model is not in the capability registry."""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        super().__init__(f"Unknown model: {model_id}")


class NoCandidateError(Exception):
    """No Layer-A survivor exists for this request/policy."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        self.codes = codes
        super().__init__(f"No routable candidate (codes={','.join(codes)})")


@dataclass(frozen=True)
class RouteRequest:
    """Facts the router needs about one chat request."""

    requested_model: str | None  # None/"auto" = router chooses
    strategy: str
    estimated_input_tokens: int
    max_tokens: int | None = None
    response_format: str | None = None
    tools_requested: bool = False
    vision_requested: bool = False
    # Provider-health snapshot input (Phase 6, LLD §1.6 step 5): providers
    # whose circuit is open right now. Part of the request facts, so the
    # same snapshot always replays the same decision.
    excluded_providers: frozenset[str] = frozenset()


def _rejection_codes(
    entry: ModelEntry,
    policy: TenantPolicy,
    request: RouteRequest,
    explicit_model: str | None,
) -> tuple[str, ...]:
    """Layer A checks for one entry; empty tuple means survivor."""
    codes: list[str] = []
    if entry.provider not in policy.allowed_providers:
        codes.append("provider_not_allowed")
    if policy.allowed_models and entry.model_id not in policy.allowed_models:
        codes.append("model_not_allowed")
    blocked_providers = policy.privacy.get("blocked_providers") or []
    if entry.provider in blocked_providers:
        codes.append("privacy_blocked_provider")
    if entry.provider in request.excluded_providers:
        codes.append("circuit_open")
    caps = entry.capabilities
    if not caps.chat:
        codes.append("capability_missing:chat")
    if request.tools_requested and not caps.tools:
        codes.append("capability_missing:tools")
    if request.vision_requested and not caps.vision:
        codes.append("capability_missing:vision")
    if request.response_format == "json_object" and not caps.structured_output:
        codes.append("capability_missing:structured_output")
    if caps.context_window is not None:
        needed = request.estimated_input_tokens + (request.max_tokens or 0)
        if needed > caps.context_window:
            codes.append("context_window_too_small")
    if explicit_model is not None and entry.model_id != explicit_model:
        codes.append("not_requested_model")
    return tuple(codes)


def _rank_key(
    entry: ModelEntry,
    *,
    strategy: str,
    category: str,
    estimated_cost: Decimal,
) -> tuple[float, ...]:
    match = 0.0 if category in entry.strengths else 1.0
    quality = -round(entry.quality_score, 6)
    cost = float(estimated_cost)
    latency = float(entry.typical_latency_ms)
    if strategy == "cost":
        return (cost, latency, quality)
    if strategy == "latency":
        return (latency, cost, quality)
    if strategy == "quality":
        return (quality, cost, latency)
    # balanced (and fixed-with-auto): category fit, then quality, cost, latency.
    return (match, quality, cost, latency)


class RoutingEngine:
    """Pure routing over a fixed catalog (no I/O, fully deterministic)."""

    def __init__(self, catalog: tuple[ModelEntry, ...]) -> None:
        self._catalog = catalog

    @property
    def catalog(self) -> tuple[ModelEntry, ...]:
        return self._catalog

    def route(
        self,
        *,
        policy: TenantPolicy,
        policy_decision: PolicyDecision,
        classification: Classification,
        request: RouteRequest,
    ) -> RoutingDecision:
        """Select a model and ordered fallbacks, or raise a routing error."""
        started = time.perf_counter()
        explicit = (
            request.requested_model
            if request.requested_model not in (None, "auto")
            else None
        )
        if explicit is not None and find_model(self._catalog, explicit) is None:
            raise UnknownModelError(explicit)

        survivors: list[ModelEntry] = []
        rejection_codes: list[str] = []
        for entry in self._catalog:
            codes = _rejection_codes(entry, policy, request, explicit)
            if codes:
                rejection_codes.extend(codes)
            else:
                survivors.append(entry)
        if not survivors:
            raise NoCandidateError(tuple(sorted(set(rejection_codes))))

        completion_estimate = request.max_tokens or DEFAULT_COMPLETION_ESTIMATE_TOKENS
        costs = {
            entry.model_id: entry.estimate_cost_usd(
                request.estimated_input_tokens, completion_estimate
            )
            for entry in survivors
        }
        ranked = sorted(
            survivors,
            key=lambda entry: (
                *_rank_key(
                    entry,
                    strategy=request.strategy,
                    category=classification.category,
                    estimated_cost=costs[entry.model_id],
                ),
                entry.model_id,
            ),
        )
        selected = ranked[0]
        fallbacks = tuple(
            FallbackCandidate(provider=entry.provider, model=entry.model_id)
            for entry in ranked[1:]
        )
        reason = (
            f"strategy={request.strategy} category={classification.category} "
            f"complexity={classification.complexity} "
            f"layer_a_survivors={len(ranked)} selected={selected.model_id}"
        )
        if explicit is not None:
            reason += f" explicit={explicit}"
        return RoutingDecision(
            provider=selected.provider,
            model=selected.model_id,
            category=classification.category,
            complexity=classification.complexity,
            confidence=classification.confidence,
            strategy=request.strategy,
            policy_result=policy_decision,
            reason=reason,
            fallbacks=fallbacks,
            estimated_cost_usd=costs[selected.model_id],
            routing_latency_ms=(time.perf_counter() - started) * 1000.0,
            survivor_count=len(ranked),
            metadata={"signals": ",".join(classification.signals)},
        )
