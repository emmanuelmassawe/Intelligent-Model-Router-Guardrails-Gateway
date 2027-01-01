"""Crude deterministic token estimator for Phase 2 size/context checks.

Accurate/provider-reported token accounting arrives in Phase 6
(LLD.md §1.9). This estimator (≈4 chars/token + per-message overhead) is
only used for *policy* size/context limits before any provider call, and
must never be presented as exact usage.
"""

from collections.abc import Iterable

CHARS_PER_TOKEN = 4
PER_MESSAGE_OVERHEAD = 4


def estimate_tokens(text: str) -> int:
    """Estimate tokens in a single text (0 for empty text)."""
    if not text:
        return 0
    return max(1, -(-len(text) // CHARS_PER_TOKEN))


def estimate_input_tokens(texts: Iterable[str]) -> int:
    """Estimate total input tokens across messages (incl. overhead)."""
    return sum(estimate_tokens(text) + PER_MESSAGE_OVERHEAD for text in texts)
