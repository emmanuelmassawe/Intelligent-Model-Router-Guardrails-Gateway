# ADR-0003 — Redis for Rate Limiting & Ephemeral State

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** HLD §5; LLD §1.10; SECURITY §4 (fail-closed/open)

## Context

Per-tenant/per-key request rates, token budgets, spend ceilings, provider
health/circuit state, and idempotency keys need fast, atomic, shared counters
across gateway instances. Financial limits must fail closed when their state
store is unavailable; availability limits may fail open with alerting.

## Decision

We will use **Redis 7** for ephemeral/shared state only (counters, circuit
state, idempotency, safe caches), via atomic Lua check-and-increment scripts.
PostgreSQL remains the source of truth; Redis never stores secrets, prompts,
or accounting truth.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Redis — selected** | Low | Medium (Lua scripts, key design) | No sensitive payloads; tenant-namespaced keys | Eviction/loss tolerated by design + fail-closed rules | Low–medium | Repository interface allows swap |
| B. DB-backed counters | Low | Medium | Same DB trust | Contention/latency on hot counters; bias against fail-closed | Low | — |
| C. In-process counters | Lowest | Low | Per-instance only ⇒ bypass by load balancing | Lost on restart | Lowest | Breaks multi-instance correctness |

## Consequences

- (+) Atomic distributed enforcement; stateless API instances.
- (−) A second datastore to operate/monitor; fail-closed behaviour means a
  Redis outage rejects spend-impacting traffic (intended, per SECURITY §4).
- (−) Free-tier Redis limits make the dev sandbox unreliable for limits —
  documented, not hidden.

## Verification

- Rate-limit/budget tests with Redis up **and** down (fake + real).
- Chaos-ish integration test: kill Redis mid-test, assert fail-closed spend
  behaviour, restore, assert reconciliation from DB aggregates.

## Future Triggers

Managed Redis/Valkey hosting choice at production time; multi-region limits
(would need a dedicated ADR).
