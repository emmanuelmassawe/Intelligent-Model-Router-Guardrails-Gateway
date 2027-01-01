"""Routing decision types (Phase 4, LLD.md §1.6, ADR-0005).

``RoutingDecision`` is the explainable output of the hybrid router:
Layer A guarantees policy validity; Layer B (rules classifier)
contributes category/complexity/prices. ``routing_latency_ms`` is the
only non-deterministic field (measured wall time) and is excluded from
replay comparisons.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from app.policies.schemas import PolicyDecision

TaskCategory = Literal[
    "coding", "writing", "analysis", "reasoning", "translation", "general"
]
Complexity = Literal["low", "medium", "high"]
RoutingStrategyName = Literal["balanced", "cost", "latency", "quality", "fixed"]


@dataclass(frozen=True)
class Classification:
    """Layer B rules-classifier output for one request."""

    category: str
    complexity: str
    confidence: float
    signals: tuple[str, ...] = ()


@dataclass(frozen=True)
class FallbackCandidate:
    """One Layer-A-valid alternative to the selected model, in rank order."""

    provider: str
    model: str


@dataclass(frozen=True)
class RoutingDecision:
    """Selected route plus the evidence needed to explain and audit it."""

    provider: str
    model: str
    category: str
    complexity: str
    confidence: float
    strategy: str
    policy_result: PolicyDecision
    reason: str
    fallbacks: tuple[FallbackCandidate, ...] = ()
    estimated_cost_usd: Decimal = Decimal("0")
    routing_latency_ms: float = 0.0
    survivor_count: int = 0
    metadata: dict[str, str] = field(default_factory=dict)

    def audit_metadata(self) -> dict[str, object]:
        """Decision-log metadata: codes/estimates only, never raw content."""
        return {
            "strategy": self.strategy,
            "category": self.category,
            "complexity": self.complexity,
            "confidence": round(self.confidence, 4),
            "selected_provider": self.provider,
            "selected_model": self.model,
            "survivor_count": self.survivor_count,
            "fallbacks": [f"{f.provider}/{f.model}" for f in self.fallbacks],
            "estimated_cost_usd": str(self.estimated_cost_usd),
            "reason": self.reason,
            "signals": list(self.metadata.get("signals", "").split(","))
            if self.metadata.get("signals")
            else [],
        }
