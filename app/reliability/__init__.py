"""app.reliability — bounded retry, circuit breaker, failover (Phase 6).

The executor only ever walks router-validated candidates (selected +
fallbacks); retries are bounded per candidate and in total, circuits
open after consecutive failures, and every attempt is auditable.
Fallback *execution* lives here; fallback *validity* is Layer A (Phase 4).
"""

from app.reliability.circuit_breaker import (
    CLOSED,
    HALF_OPEN,
    OPEN,
    CircuitBreaker,
    CircuitRegistry,
)
from app.reliability.failover import (
    AttemptOutcome,
    Candidate,
    ExecutionResult,
    ReliabilityExhaustedError,
    ReliabilityService,
)
from app.reliability.retry import RetryPolicy
from app.reliability.timeout import with_attempt_timeout

__all__ = [
    "CLOSED",
    "HALF_OPEN",
    "OPEN",
    "AttemptOutcome",
    "Candidate",
    "CircuitBreaker",
    "CircuitRegistry",
    "ExecutionResult",
    "ReliabilityExhaustedError",
    "ReliabilityService",
    "RetryPolicy",
    "with_attempt_timeout",
]
