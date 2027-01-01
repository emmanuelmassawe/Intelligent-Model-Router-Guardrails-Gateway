"""Unit tests for Phase 6 reliability primitives (retry, breaker, failover)."""

import asyncio
from collections.abc import Coroutine
from typing import Any

import pytest
from app.core.exceptions import (
    ProviderError,
    ProviderUnavailableError,
    UpstreamRateLimitedError,
)
from app.providers.base import ProviderMessage, ProviderRequest, ProviderResponse
from app.providers.stub import StubProviderAdapter
from app.reliability.circuit_breaker import (
    HALF_OPEN,
    OPEN,
    CircuitBreaker,
    CircuitRegistry,
)
from app.reliability.failover import (
    AttemptOutcome,
    ReliabilityExhaustedError,
    ReliabilityService,
)
from app.reliability.retry import RetryPolicy


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class ScriptedAdapter(StubProviderAdapter):
    """Stub adapter with a scripted outcome list (errors or success)."""

    def __init__(self, script: list[BaseException | None]) -> None:
        self._script = list(script)
        self.calls = 0

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        outcome = self._script.pop(0) if self._script else None
        if outcome is not None:
            raise outcome
        return await super().generate(request)


def _no_sleep(_: float) -> Coroutine[object, object, None]:
    async def _idle() -> None:
        return None

    return _idle()


def _script_for(behaviour: str) -> list[BaseException | None]:
    if behaviour == "ok":
        return [None]
    if behaviour == "unavailable":
        return [ProviderUnavailableError() for _ in range(10)]
    if behaviour == "error":
        return [ProviderError() for _ in range(10)]
    if behaviour == "rate":
        return [UpstreamRateLimitedError() for _ in range(10)]
    return [None]


def _executor(
    behaviours: list[str],
    *,
    per_candidate: int = 2,
    total: int = 4,
    circuits: CircuitRegistry | None = None,
    timeout: float = 60.0,
) -> tuple[ReliabilityService, list[ScriptedAdapter]]:
    adapters = [ScriptedAdapter(_script_for(b)) for b in behaviours]
    policy = RetryPolicy(
        max_attempts_per_candidate=per_candidate, max_total_attempts=total
    )
    service = ReliabilityService(
        policy=policy,
        circuits=circuits or CircuitRegistry(),
        attempt_timeout_seconds=timeout,
        sleep=_no_sleep,
    )
    return service, adapters


def _candidates(adapters: list[ScriptedAdapter]) -> list[tuple[Any, str]]:
    return [(adapter, "stub-1") for adapter in adapters]


def _request(model: str) -> ProviderRequest:
    return ProviderRequest(
        model=model, messages=(ProviderMessage(role="user", content="hi"),)
    )


class TestRetryPolicy:
    def test_bounds_and_backoff(self) -> None:
        policy = RetryPolicy()
        assert policy.max_attempts_per_candidate == 2
        assert policy.max_total_attempts == 4
        # delay_for is 1-based: first retry waits the base delay.
        assert policy.delay_for(1) == 0.2
        assert policy.delay_for(2) == 0.4
        assert policy.delay_for(3) == 0.8
        assert policy.delay_for(10) == 5.0  # capped

    def test_validation(self) -> None:
        with pytest.raises(ValueError):
            RetryPolicy(max_attempts_per_candidate=0)
        with pytest.raises(ValueError):
            RetryPolicy(max_attempts_per_candidate=3, max_total_attempts=2)
        with pytest.raises(ValueError):
            RetryPolicy(base_delay_seconds=-1.0)


class TestCircuitBreaker:
    def test_lifecycle(self) -> None:
        clock = FakeClock()
        breaker = CircuitBreaker(
            failure_threshold=3, cooldown_seconds=30.0, clock=clock
        )
        assert breaker.allow_request()
        breaker.record_failure()
        breaker.record_failure()
        assert breaker.state == "closed"
        breaker.record_failure()
        assert breaker.state == OPEN
        assert not breaker.allow_request()
        clock.now = 29.0
        assert breaker.state == OPEN
        clock.now = 30.0
        assert breaker.state == HALF_OPEN
        assert breaker.allow_request()  # the one trial
        assert not breaker.allow_request()  # no second trial in flight
        breaker.record_success()
        assert breaker.state == "closed"

    def test_half_open_failure_reopens(self) -> None:
        clock = FakeClock()
        breaker = CircuitBreaker(
            failure_threshold=1, cooldown_seconds=10.0, clock=clock
        )
        breaker.record_failure()
        assert breaker.state == OPEN
        clock.now = 10.0
        assert breaker.allow_request()
        breaker.record_failure()
        assert breaker.state == OPEN
        clock.now = 19.0
        assert breaker.state == OPEN
        clock.now = 20.0
        assert breaker.state == HALF_OPEN

    def test_registry_snapshot(self) -> None:
        clock = FakeClock()
        registry = CircuitRegistry(failure_threshold=1, clock=clock)
        registry.for_provider("a").record_failure()
        registry.for_provider("b")
        assert registry.open_providers() == frozenset({"a"})
        assert registry.snapshot() == {"a": OPEN, "b": "closed"}


class TestFailoverExecutor:
    async def test_success_first_try(self) -> None:
        service, adapters = _executor(["ok"])
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert result.response.model == "stub-1"
        assert len(result.attempts) == 1
        assert result.attempts[0].outcome == "success"

    async def test_retry_then_success_same_candidate(self) -> None:
        service, adapters = _executor(["unavailable"], per_candidate=2)
        adapters[0]._script = [ProviderUnavailableError(), None]
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert adapters[0].calls == 2
        assert [a.outcome for a in result.attempts] == [
            "provider_unavailable",
            "success",
        ]

    async def test_failover_to_next_candidate(self) -> None:
        service, adapters = _executor(["unavailable", "ok"])
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert result.response.provider == "stub"
        assert adapters[0].calls == 2  # retried once, then moved on
        assert adapters[1].calls == 1
        assert result.attempts[-1].outcome == "success"

    async def test_total_attempts_bounded(self) -> None:
        service, adapters = _executor(
            ["unavailable", "unavailable", "unavailable"],
            per_candidate=2,
            total=3,
        )
        with pytest.raises(ReliabilityExhaustedError) as raised:
            await service.execute(
                candidates=_candidates(adapters), make_request=_request
            )
        assert len(raised.value.attempts) == 3
        assert raised.value.last_error.code == "provider_unavailable"

    async def test_non_retryable_error_fails_over_without_retry(self) -> None:
        service, adapters = _executor(["error", "ok"])
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert adapters[0].calls == 1  # ProviderError not retried same-candidate
        assert result.response.provider == "stub"

    async def test_rate_limited_is_retryable(self) -> None:
        service, adapters = _executor(["rate"])
        adapters[0]._script = [UpstreamRateLimitedError(), None]
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert adapters[0].calls == 2
        assert result.attempts[0].outcome == "provider_error"

    async def test_open_circuit_skipped(self) -> None:
        circuits = CircuitRegistry(failure_threshold=1)
        circuits.for_provider("stub").record_failure()
        service, adapters = _executor(["ok"], circuits=circuits)
        with pytest.raises(ReliabilityExhaustedError) as raised:
            await service.execute(
                candidates=_candidates(adapters), make_request=_request
            )
        assert adapters[0].calls == 0
        assert raised.value.attempts[0].outcome == "circuit_open"

    async def test_unexpected_error_fails_over(self) -> None:
        service, adapters = _executor(["ok", "ok"])
        adapters[0]._script = [RuntimeError("boom")]
        result = await service.execute(
            candidates=_candidates(adapters), make_request=_request
        )
        assert result.attempts[0].outcome == "unexpected_error"

    async def test_attempt_timeout_enforced(self) -> None:
        class HangingAdapter(StubProviderAdapter):
            async def generate(self, request: ProviderRequest) -> ProviderResponse:
                await asyncio.sleep(10)
                return await super().generate(request)  # pragma: no cover

        policy = RetryPolicy(max_attempts_per_candidate=1, max_total_attempts=1)
        service = ReliabilityService(
            policy=policy,
            circuits=CircuitRegistry(),
            attempt_timeout_seconds=0.05,
            sleep=_no_sleep,
        )
        with pytest.raises(ReliabilityExhaustedError) as raised:
            await service.execute(
                candidates=[(HangingAdapter(), "stub-1")],
                make_request=_request,
            )
        assert raised.value.last_error.code == "timeout"
        assert raised.value.attempts[0].outcome == "timeout"

    async def test_outcome_audit_shape(self) -> None:
        outcome = AttemptOutcome(
            provider="openai",
            model="gpt-x",
            outcome="success",
            error_code=None,
            latency_ms=12.3456,
            attempt_index=1,
        )
        meta = outcome.audit_metadata()
        assert meta["latency_ms"] == 12.346
        assert set(meta) == {
            "provider",
            "model",
            "outcome",
            "error_code",
            "latency_ms",
            "attempt_index",
        }
