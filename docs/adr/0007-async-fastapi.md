# ADR-0007 — Async FastAPI Execution Model

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** HLD §3/§8; LLD §5; PRD §8

## Context

The gateway workload is I/O-bound: provider HTTP calls, Redis counters, DB
queries, and NeMo checks dominate; CPU work is bounded validation. Concurrency
must be controlled (bounded provider semaphore, explicit DB pool) rather than
accidental.

## Decision

We will use **async FastAPI + uvicorn**: async handlers, async DB (SQLAlchemy
2.x async), async Redis, pooled httpx per provider, no blocking I/O on the
event loop. Cancellation propagates to provider calls. Sync CPU-heavy work
(if ever needed) runs in a bounded threadpool with an explicit decision.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Async FastAPI (selected)** | Low | Medium (async discipline) | No change vs sync; timeouts/cancellation cleaner | High concurrency per process; backpressure via bounded pools | Low | Sync workers remain possible behind interfaces |
| B. Sync Django/Flask + workers | Low | Low–medium | Mature defaults | Thread-per-request efficiency lower for long provider calls | Low | Framework rewrite |

## Consequences

- (+) One process handles many in-flight provider calls with bounded
  resources; matches NeMo's async APIs (`check_async`, `generate_async`).
- (−) Async bugs (blocking calls, unawaited coroutines) must be policed by
  lint/tests; team discipline required.

## Verification

- Lint rules against blocking calls in async paths; load test in Phase 7
  records actual concurrency/latency (unmeasured until then).

## Future Triggers

CPU-bound guardrail models requiring process isolation (would revisit sync
offload or a worker process — new ADR required).
