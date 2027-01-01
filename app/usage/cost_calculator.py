"""Estimated-cost calculator (Phase 6, LLD §1.9).

Prices come from the routing catalog fixtures; every figure is an
*estimate* (``cost_estimate=True`` in API responses) and records the
``pricing_version`` it was computed with. This module must not import
``app.routing`` (layer order) — it accepts any object exposing
``estimate_cost_usd`` (the catalog ``ModelEntry`` shape) structurally.
``PRICING_VERSION`` mirrors the catalog version that carries the
fixtures; a unit test pins the equality.
"""

from decimal import Decimal
from typing import Protocol


class PricedModel(Protocol):
    """Structural shape of a catalog entry (avoids upward imports)."""

    def estimate_cost_usd(self, prompt_tokens: int, completion_tokens: int) -> Decimal:
        """Estimate USD cost for the given token counts."""
        ...


PRICING_VERSION = "catalog-v2-phase5-adapters"


def estimate_cost_usd(
    entry: PricedModel | None, prompt_tokens: int, completion_tokens: int
) -> Decimal:
    """Estimate USD cost; unknown models estimate to 0 (never invent prices)."""
    if entry is None:
        return Decimal("0")
    return entry.estimate_cost_usd(prompt_tokens, completion_tokens)
