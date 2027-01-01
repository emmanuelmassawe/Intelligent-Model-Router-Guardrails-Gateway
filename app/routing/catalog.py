"""Model capability registry (Phases 4-5).

The catalog is the router's view of what may be selected: one entry per
model with capabilities, category strengths, and registry fixtures for
quality/latency/pricing used only for *ranking* and cost *estimates*.
Fixtures below are placeholders to verify against provider pricing/
capability docs before enabling a provider in production; Phase 6
accounting replaces estimates with the priced catalog. They are routing
fixtures, never presented as measurements.

``catalog_from_adapters`` builds the registry from configured provider
adapters (Phase 5): the stub is always present; real providers appear
only when their server-configured key exists.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.providers.base import CapabilitySet, ProviderAdapter
from app.providers.openai_compatible import OpenAICompatibleAdapter
from app.providers.stub import STUB_MODEL, StubProviderAdapter

CATALOG_VERSION = "catalog-v2-phase5-adapters"

_ALL_CATEGORIES = frozenset(
    {"general", "coding", "writing", "analysis", "reasoning", "translation"}
)

# Per-model ranking fixtures: strengths, quality (0..1), latency ms,
# input/output price per 1M tokens USD. NOT measured values.
MODEL_FIXTURES: dict[str, dict[str, Any]] = {
    STUB_MODEL: {
        "strengths": frozenset(
            {"general", "coding", "writing", "analysis", "translation"}
        ),
        "quality_score": 0.5,
        "typical_latency_ms": 1.0,
        "input_price_per_mtok_usd": Decimal("0"),
        "output_price_per_mtok_usd": Decimal("0"),
    },
    "gpt-4o-mini": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.80,
        "typical_latency_ms": 120.0,
        "input_price_per_mtok_usd": Decimal("0.15"),
        "output_price_per_mtok_usd": Decimal("0.60"),
    },
    "gpt-4o": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.95,
        "typical_latency_ms": 250.0,
        "input_price_per_mtok_usd": Decimal("2.50"),
        "output_price_per_mtok_usd": Decimal("10.00"),
    },
    "gemini-2.0-flash": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.85,
        "typical_latency_ms": 100.0,
        "input_price_per_mtok_usd": Decimal("0.10"),
        "output_price_per_mtok_usd": Decimal("0.40"),
    },
    "gemini-1.5-pro": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.92,
        "typical_latency_ms": 180.0,
        "input_price_per_mtok_usd": Decimal("1.25"),
        "output_price_per_mtok_usd": Decimal("5.00"),
    },
    "claude-3-5-sonnet-latest": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.94,
        "typical_latency_ms": 220.0,
        "input_price_per_mtok_usd": Decimal("3.00"),
        "output_price_per_mtok_usd": Decimal("15.00"),
    },
    "claude-3-5-haiku-latest": {
        "strengths": _ALL_CATEGORIES,
        "quality_score": 0.82,
        "typical_latency_ms": 90.0,
        "input_price_per_mtok_usd": Decimal("0.80"),
        "output_price_per_mtok_usd": Decimal("4.00"),
    },
}

_DEFAULT_FIXTURE: dict[str, Any] = {
    "strengths": frozenset({"general"}),
    "quality_score": 0.5,
    "typical_latency_ms": 50.0,
    "input_price_per_mtok_usd": Decimal("0"),
    "output_price_per_mtok_usd": Decimal("0"),
}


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


def _entry_for(adapter: ProviderAdapter, model_id: str) -> ModelEntry:
    fixture = MODEL_FIXTURES.get(model_id, _DEFAULT_FIXTURE)
    return ModelEntry(
        model_id=model_id,
        provider=adapter.name,
        capabilities=adapter.capabilities,
        strengths=fixture["strengths"],
        quality_score=fixture["quality_score"],
        typical_latency_ms=fixture["typical_latency_ms"],
        input_price_per_mtok_usd=fixture["input_price_per_mtok_usd"],
        output_price_per_mtok_usd=fixture["output_price_per_mtok_usd"],
    )


def catalog_from_adapters(
    adapters: Iterable[ProviderAdapter],
) -> tuple[ModelEntry, ...]:
    """Build catalog entries for every model each adapter serves."""
    entries: list[ModelEntry] = []
    for adapter in adapters:
        if isinstance(adapter, StubProviderAdapter):
            model_ids: tuple[str, ...] = (STUB_MODEL,)
        elif isinstance(adapter, OpenAICompatibleAdapter):
            model_ids = adapter.models
        else:  # pragma: no cover - future adapter kinds register models explicitly
            model_ids = ()
        entries.extend(_entry_for(adapter, model_id) for model_id in model_ids)
    return tuple(entries)


def default_catalog() -> tuple[ModelEntry, ...]:
    """Stub-only catalog (backwards-compatible default for tests/tools)."""
    return catalog_from_adapters([StubProviderAdapter()])


def find_model(catalog: tuple[ModelEntry, ...], model_id: str) -> ModelEntry | None:
    """Return the catalog entry for ``model_id`` or None (duplicates: first)."""
    for entry in catalog:
        if entry.model_id == model_id:
            return entry
    return None
