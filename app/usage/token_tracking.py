"""Token-count resolution for accounting (Phase 6, LLD §1.9).

Adapters already prefer provider-reported counts and fall back to the
labelled local estimator (Phase 5 contract); this module owns the
accounting-side invariants: non-negative counts and the total.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class TokenCounts:
    """Resolved per-request token counts for one usage record."""

    prompt_tokens: int
    completion_tokens: int

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens


def resolve_counts(reported_prompt: int, reported_completion: int) -> TokenCounts:
    """Validate adapter-reported counts (estimates arrive already labelled)."""
    return TokenCounts(
        prompt_tokens=max(0, reported_prompt),
        completion_tokens=max(0, reported_completion),
    )
