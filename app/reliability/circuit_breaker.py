"""Per-provider circuit breaker (Phase 6, LLD §1.8).

State machine: CLOSED → (failures ≥ threshold) → OPEN → (cooldown
elapsed) → HALF_OPEN (one trial) → success ⇒ CLOSED, failure ⇒ OPEN.

Deviation from LLD sketch (recorded): state lives in-process, not
Redis. SECURITY.md §4 requires "last known state" when Redis is down,
which an in-process breaker satisfies trivially for a single-instance
deployment; Redis-backed shared state is a future trigger (ADR-0003)
when several gateway instances share providers. Router Layer A reads
the open-provider snapshot (Phase 6 wiring), keeping decisions pure
given the snapshot.
"""

import time
from collections.abc import Callable

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"


class CircuitBreaker:
    """One provider's breaker with an injectable clock."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open_trial_in_flight = False

    @property
    def state(self) -> str:
        """Current state label, evaluated lazily against the clock."""
        if self._opened_at is None:
            return CLOSED
        if self._clock() - self._opened_at >= self._cooldown_seconds:
            return HALF_OPEN
        return OPEN

    def allow_request(self) -> bool:
        """Whether a call may proceed now (half-open admits one trial)."""
        current = self.state
        if current == CLOSED:
            return True
        if current == OPEN:
            return False
        # HALF_OPEN: exactly one trial until its outcome is recorded.
        if self._half_open_trial_in_flight:
            return False
        self._half_open_trial_in_flight = True
        return True

    def record_success(self) -> None:
        """Close the breaker and reset the failure counter."""
        self._consecutive_failures = 0
        self._opened_at = None
        self._half_open_trial_in_flight = False

    def record_failure(self) -> None:
        """Count a failure; open (or re-open after a failed trial) at threshold."""
        self._half_open_trial_in_flight = False
        self._consecutive_failures += 1
        if (
            self.state == HALF_OPEN
            or self._opened_at is not None
            or self._consecutive_failures >= self._failure_threshold
        ):
            self._opened_at = self._clock()


class CircuitRegistry:
    """Provider name → CircuitBreaker, created lazily."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._breakers: dict[str, CircuitBreaker] = {}

    def for_provider(self, provider: str) -> CircuitBreaker:
        """Return (creating) the breaker for one provider."""
        breaker = self._breakers.get(provider)
        if breaker is None:
            breaker = CircuitBreaker(
                failure_threshold=self._threshold,
                cooldown_seconds=self._cooldown,
                clock=self._clock,
            )
            self._breakers[provider] = breaker
        return breaker

    def snapshot(self) -> dict[str, str]:
        """Provider → state label (readiness/metrics/observability)."""
        return {name: breaker.state for name, breaker in self._breakers.items()}

    def open_providers(self) -> frozenset[str]:
        """Providers the router must exclude at Layer A right now."""
        return frozenset(
            name for name, breaker in self._breakers.items() if breaker.state == OPEN
        )
