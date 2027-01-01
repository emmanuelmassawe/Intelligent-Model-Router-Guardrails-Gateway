"""Bounded retry + circuit-aware failover executor (Phase 6, LLD §1.8).

Candidates arrive pre-validated by the router (selected model first,
then Layer-A-valid fallbacks in rank order) — this executor can never
invent a route: it only walks the given list, bounded by the retry
policy, skipping providers whose circuit is open. Every attempt's
outcome is returned for audit/metrics; the last gateway error is
re-raised when all candidates are exhausted.
"""

import asyncio
import time
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass

from app.core.exceptions import (
    GatewayError,
    GatewayTimeoutError,
    ProviderUnavailableError,
    UpstreamRateLimitedError,
)
from app.core.logging import get_logger
from app.providers.base import ProviderAdapter, ProviderRequest, ProviderResponse
from app.reliability.circuit_breaker import CircuitRegistry
from app.reliability.retry import RetryPolicy
from app.reliability.timeout import with_attempt_timeout

logger = get_logger(__name__)

# (adapter, model_id) pairs in routing rank order.
Candidate = tuple[ProviderAdapter, str]


@dataclass(frozen=True)
class AttemptOutcome:
    """One provider attempt, for audit + metrics (codes only, no content)."""

    provider: str
    model: str
    # success | provider_error | provider_unavailable | timeout |
    # circuit_open | unexpected_error (gateway codes for the first five).
    outcome: str
    error_code: str | None
    latency_ms: float
    attempt_index: int  # 1-based across the whole execution

    def audit_metadata(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.model,
            "outcome": self.outcome,
            "error_code": self.error_code,
            "latency_ms": round(self.latency_ms, 3),
            "attempt_index": self.attempt_index,
        }


@dataclass(frozen=True)
class ExecutionResult:
    """Successful execution: response plus the full attempt trail."""

    response: ProviderResponse
    attempts: tuple[AttemptOutcome, ...]


def _is_retryable(exc: GatewayError) -> bool:
    """Errors worth retrying on the *same* candidate before failover."""
    return isinstance(
        exc, (GatewayTimeoutError, ProviderUnavailableError, UpstreamRateLimitedError)
    )


class ReliabilityExhaustedError(Exception):
    """All candidates exhausted: carries the attempt trail + last gateway error."""

    def __init__(
        self, last_error: GatewayError, attempts: tuple[AttemptOutcome, ...]
    ) -> None:
        self.last_error = last_error
        self.attempts = attempts
        super().__init__("all provider candidates exhausted")


class ReliabilityService:
    """Execute one provider request with bounded retries + failover."""

    def __init__(
        self,
        *,
        policy: RetryPolicy,
        circuits: CircuitRegistry,
        attempt_timeout_seconds: float = 60.0,
        sleep: Callable[[float], Coroutine[object, object, None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._policy = policy
        self._circuits = circuits
        self._attempt_timeout_seconds = attempt_timeout_seconds
        self._sleep = sleep
        self._clock = clock

    @property
    def circuits(self) -> CircuitRegistry:
        return self._circuits

    async def execute(
        self,
        *,
        candidates: Sequence[Candidate],
        make_request: Callable[[str], ProviderRequest],
    ) -> ExecutionResult:
        """Try candidates in order; raise ReliabilityExhaustedError if all fail."""
        attempts: list[AttemptOutcome] = []
        total = 0
        last_error: GatewayError | None = None

        for adapter, model in candidates:
            breaker = self._circuits.for_provider(adapter.name)
            tries_left = self._policy.max_attempts_per_candidate
            while tries_left > 0 and total < self._policy.max_total_attempts:
                if not breaker.allow_request():
                    attempts.append(
                        AttemptOutcome(
                            provider=adapter.name,
                            model=model,
                            outcome="circuit_open",
                            error_code=None,
                            latency_ms=0.0,
                            attempt_index=total + 1,
                        )
                    )
                    break
                total += 1
                tries_left -= 1
                started = self._clock()
                try:
                    response = await with_attempt_timeout(
                        adapter.generate(make_request(model)),
                        self._attempt_timeout_seconds,
                    )
                except GatewayError as exc:
                    latency_ms = (self._clock() - started) * 1000.0
                    breaker.record_failure()
                    attempts.append(
                        AttemptOutcome(
                            provider=adapter.name,
                            model=model,
                            outcome=exc.code,
                            error_code=exc.code,
                            latency_ms=latency_ms,
                            attempt_index=total,
                        )
                    )
                    last_error = exc
                    if (
                        _is_retryable(exc)
                        and tries_left > 0
                        and total < self._policy.max_total_attempts
                    ):
                        await self._sleep(self._policy.delay_for(total))
                        continue
                    break
                except Exception as exc:  # adapter contract breach: fail over safely
                    latency_ms = (self._clock() - started) * 1000.0
                    breaker.record_failure()
                    attempts.append(
                        AttemptOutcome(
                            provider=adapter.name,
                            model=model,
                            outcome="unexpected_error",
                            error_code=type(exc).__name__,
                            latency_ms=latency_ms,
                            attempt_index=total,
                        )
                    )
                    logger.warning(
                        "provider %s raised unexpected %s; failing over",
                        adapter.name,
                        type(exc).__name__,
                    )
                    last_error = ProviderUnavailableError()
                    break
                latency_ms = (self._clock() - started) * 1000.0
                breaker.record_success()
                attempts.append(
                    AttemptOutcome(
                        provider=adapter.name,
                        model=model,
                        outcome="success",
                        error_code=None,
                        latency_ms=latency_ms,
                        attempt_index=total,
                    )
                )
                return ExecutionResult(response=response, attempts=tuple(attempts))
            if total >= self._policy.max_total_attempts:
                break

        raise ReliabilityExhaustedError(
            last_error or ProviderUnavailableError(), tuple(attempts)
        )
