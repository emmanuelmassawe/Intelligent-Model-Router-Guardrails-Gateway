# ADR-0002 — PostgreSQL as System of Record

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** HLD §5; LLD §2; SECURITY T02/T12

## Context

Tenants, hashed keys, policies, provider/model config, pricing versions,
usage records, and audit events need integrity, transactions, and
tenant-scoped querying. Row-Level Security is desirable defense in depth.

## Decision

We will use **PostgreSQL 16** as the only system of record, with SQLAlchemy
2.x (async) + Alembic migrations. Schema per LLD §2. RLS evaluated in Phase 2
and enabled where it does not break repository patterns.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. PostgreSQL 16 — selected** | Low (free/local/CI services) | Medium | RLS, parameterized ORM, least-privilege users | ACID; mature backups | Low–medium | Standard SQL; portable |
| B. SQLite | Lowest | Low | No RLS, weak concurrency, single-file risk | Locking under concurrent writes | Low | Rewrite of async/concurrency assumptions |
| C. NoSQL document store | Medium | Medium | Tenant isolation must be hand-built; no RLS equivalent | Eventual-consistency risks for accounting | Medium | Data-model rewrite |
| D. Dedicated vector DB now | Medium–high | High | Unneeded attack surface | Unneeded | High | Drop when RAG arrives |

## Consequences

- (+) One transactional truth for money-adjacent records (usage/audit).
- (+) RLS gives a second tenant-isolation layer below the application.
- (−) Schema/migration discipline required; free-tier Postgres is disposable
  (see DEPLOYMENT §5) — backups are a pre-production requirement.
- (−) No vector search until a real RAG requirement exists (non-goal, PRD §3).

## Verification

- Migration tests from empty DB in CI.
- Tenant-isolation tests at repository layer even before RLS; RLS tests after.

## Future Triggers

RAG/vector requirements (separate ADR), read-scale beyond one primary
(read replicas), or multi-region residency requirements.
