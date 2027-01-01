"""Routing service: classifier + engine orchestration (Phase 4).

The service is synchronous and pure (no I/O): the chat endpoint calls
it between input guardrails and the provider call, then persists the
decision via the audit repository. Fallback *execution* belongs to
Phase 6 reliability; Phase 4 records the ordered fallbacks.
"""

from collections.abc import Sequence

from app.policies.schemas import PolicyDecision, TenantPolicy
from app.routing.catalog import ModelEntry, find_model
from app.routing.classifier import classify
from app.routing.engine import RouteRequest, RoutingEngine
from app.routing.schemas import RoutingDecision


class RoutingService:
    """Classify, filter (Layer A), and rank (Layer B) for one request."""

    def __init__(self, catalog: tuple[ModelEntry, ...]) -> None:
        self._engine = RoutingEngine(catalog)

    @property
    def catalog(self) -> tuple[ModelEntry, ...]:
        return self._engine.catalog

    def find_model(self, model_id: str) -> ModelEntry | None:
        """Catalog lookup used for policy pre-checks and /v1/models."""
        return find_model(self._engine.catalog, model_id)

    def route(
        self,
        *,
        texts: Sequence[str],
        policy: TenantPolicy,
        policy_decision: PolicyDecision,
        requested_model: str | None,
        strategy: str,
        estimated_input_tokens: int,
        max_tokens: int | None = None,
        response_format: str | None = None,
        tools_requested: bool = False,
        vision_requested: bool = False,
        excluded_providers: frozenset[str] = frozenset(),
    ) -> RoutingDecision:
        """Run Layer B classification, then Layer A+B engine selection."""
        classification = classify(
            texts,
            response_format=response_format,
            tools_requested=tools_requested,
        )
        return self._engine.route(
            policy=policy,
            policy_decision=policy_decision,
            classification=classification,
            request=RouteRequest(
                requested_model=requested_model,
                strategy=strategy,
                estimated_input_tokens=estimated_input_tokens,
                max_tokens=max_tokens,
                response_format=response_format,
                tools_requested=tools_requested,
                vision_requested=vision_requested,
                excluded_providers=excluded_providers,
            ),
        )
