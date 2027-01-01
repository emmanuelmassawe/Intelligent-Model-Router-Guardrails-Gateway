# ADR-0001 — Modular Monolith with FastAPI

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** HLD §3, §11; `agent.md` §18

## Context

One deployable gateway must own auth, policy, guardrails, routing, providers,
accounting, and observability consistently. The team is small; the deployment
target initially includes a free-tier host. Boundaries must still be real
(enforceable, testable) so modules can be extracted later if justified.

## Decision

We will build a **modular monolith**: one FastAPI application, internal modules
(`app/auth`, `app/policies`, `app/guardrails`, `app/routing`, `app/providers`,
…) with documented interfaces (LLD) and enforced boundaries (import-linter +
tests). FastAPI + uvicorn, async.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Modular monolith (FastAPI) — selected** | Low (one service) | Low–medium | Single auth/policy enforcement point; easy audit | One failure domain; simple deploys/rollbacks | Low | Extract a module to a service later behind its LLD interface |
| B. Microservices from day one | High (multiple services, networks) | High | More auth boundaries to get right; distributed policy risk | Partial failures everywhere; harder accounting consistency | High | Hard to consolidate back |
| C. Serverless functions | Low idle cost | Medium | Cold-start + vendor constraints on long provider calls | Duration limits conflict with retries/failover | Medium | Rewrite of request path |
| D. Django monolith | Low | Medium | Mature auth/admin, but sync-first ergonomics for provider I/O | Fine | Low | Framework swap = rewrite |

## Consequences

- (+) Consistency: policy/guardrails/accounting in one transaction-aware path.
- (+) Simplest deployment that satisfies the plan; fits free-tier demo.
- (−) One deployable scales/fails as a unit; noisy-neighbour risk inside process.
- (−) Discipline required: without enforced boundaries it degenerates into a
  big ball of mud. Mitigation: import-linter contracts in CI (Phase 1).

## Verification

- Import-linter boundary checks pass in CI.
- A module extraction drill (paper exercise) in Phase 7 review: guardrails or
  providers could be extracted without API changes.

## Future Triggers

Independent scaling needs, team growth, or compliance isolation requirements
(each requiring its own ADR).
