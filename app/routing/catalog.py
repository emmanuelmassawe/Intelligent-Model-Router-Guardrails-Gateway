"""Model capability registry (Phase 4).

The catalog is the router's view of what may be selected: one entry per
model with capabilities, category strengths, and registry fixtures for
quality/latency/pricing used only for *ranking* (real provider pricing
and measured quality arrive in Phases 5-6; stub figures are routing
fixtures, never presented as measurements).

Phase 5 extends the catalog as real adapters register; the router and
policy-compliance suite are written against this registry shape.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.providers.base import CapabilitySet
from app.providers.stub import STUB_MODEL, StubProviderAdapter

CATALOG_VERSION = "catalog-v1-stub-only"


@dataclass(frozen=True)
class ModelEntry:
    """One routable model in the capability registry."""

    model_id: str
    provider: str
    capabilities: CapabilitySet
    strengths: frozenset[str] = frozenset({"general"})
    quality_score: float = 0.5  # registry fixture 0..1, ranking only
    typical_latency_ms: float = 1.0  # registry fixture, ranking only
    input_price_per_mtok_usd: Decimal = Decimal("0")
    output_price_per_mtok_usd: Decimal = Decimal("0")

    def estimate_cost_usd(self, prompt_tokens: int, completion_tokens: int) -> Decimal:
        """Rough pre-call cost estimate from registry prices (labelled estimated)."""
        input_cost = (
            self.input_price_per_mtok_usd * Decimal(prompt_tokens) / Decimal(1_000_000)
        )
        output_cost = (
            self.output_price_per_mtok_usd
            * Decimal(completion_tokens)
            / Decimal(1_000_000)
        )
        return input_cost + output_cost


def default_catalog() -> tuple[ModelEntry, ...]:
    """Phase 4 catalog: the stub model only (real providers in Phase 5)."""
    stub_capabilities = StubProviderAdapter.capabilities
    return (
        ModelEntry(
            model_id=STUB_MODEL,
            provider=StubProviderAdapter.name,
            capabilities=stub_capabilities,
            strengths=frozenset(
                {"general", "coding", "writing", "analysis", "translation"}
            ),
            quality_score=0.5,
            typical_latency_ms=1.0,
        ),
    )


def find_model(catalog: tuple[ModelEntry, ...], model_id: str) -> ModelEntry | None:
    """Return the catalog entry for ``model_id`` or None (duplicates: first)."""
    for entry in catalog:
        if entry.model_id == model_id:
            return entry
    return None
