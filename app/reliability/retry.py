"""Bounded retry policy (Phase 6, LLD §1.8).

Retries are always bounded — per candidate and in total — with
exponential backoff capped at ``max_delay_seconds``. Jitter is opt-in
(``jitter=True``) so default behaviour stays deterministic and exactly
replayable in tests; production can enable it via settings.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """Attempt bounds + backoff shape for provider calls."""

    max_attempts_per_candidate: int = 2
    max_total_attempts: int = 4
    base_delay_seconds: float = 0.2
    max_delay_seconds: float = 5.0
    jitter: bool = False
    _random_fn: Callable[[], float] = random.random

    def __post_init__(self) -> None:
        if self.max_attempts_per_candidate < 1:
            raise ValueError("max_attempts_per_candidate must be >= 1")
        if self.max_total_attempts < self.max_attempts_per_candidate:
            raise ValueError("max_total_attempts must be >= max_attempts_per_candidate")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("backoff delays must be non-negative")

    def delay_for(self, retry_index: int) -> float:
        """Backoff before retry number ``retry_index`` (1-based), capped."""
        exponent = max(0, retry_index - 1)
        delay = min(self.max_delay_seconds, self.base_delay_seconds * (2**exponent))
        if self.jitter and delay > 0:
            delay += self._random_fn() * self.base_delay_seconds
        return delay
