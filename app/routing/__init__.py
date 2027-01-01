"""app.routing — hybrid router: Layer A policy filters, Layer B classifier.

Implemented in Phase 4 (LLD.md §1.6, ADR-0005): deterministic Layer A
validity (tenant policy, capabilities, context, privacy) always runs
before advisory Layer B ranking (rules classifier + strategy). Layer B
can never override Layer A; every decision is explainable and replayable.
"""

from app.routing.catalog import CATALOG_VERSION, ModelEntry, default_catalog, find_model
from app.routing.classifier import classify
from app.routing.engine import (
    NoCandidateError,
    RouteRequest,
    RoutingEngine,
    UnknownModelError,
)
from app.routing.schemas import (
    Classification,
    FallbackCandidate,
    RoutingDecision,
)
from app.routing.service import RoutingService

__all__ = [
    "CATALOG_VERSION",
    "Classification",
    "FallbackCandidate",
    "ModelEntry",
    "NoCandidateError",
    "RouteRequest",
    "RoutingDecision",
    "RoutingEngine",
    "RoutingService",
    "UnknownModelError",
    "classify",
    "default_catalog",
    "find_model",
]
