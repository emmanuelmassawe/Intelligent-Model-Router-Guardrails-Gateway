# DEPLOYMENT — Environments, Operations & Runbooks

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Status:** Design only. Nothing is deployed in Phase 0; no cloud resources or
real provider keys have been created.

---

## 1. Deployment Topology (target)

```mermaid
flowchart LR
    Client["Client applications"] --> Proxy["Platform proxy / LB<br/>(TLS termination)"]
    Proxy --> API["Gateway API<br/>FastAPI + uvicorn (Docker)"]
    API --> PG[("PostgreSQL 16")]
    API --> Redis[("Redis 7")]
    API --> Providers["LLM providers (HTTPS)"]
    API -.-> Obs["Prometheus / OTLP collector"]
```

- One Docker image, one gateway process type. Stateless API; all shared state
  in PostgreSQL/Redis.
- Behind the gateway there is **no** NeMo server, queue, or vector DB in the
  initial architecture (see `docs/adr/0004-nemo-integration.md`).

---

## 2. Environments

| Env | Purpose | Data | Providers |
|---|---|---|---|
| `local` | Development | Disposable local PG/Redis (Compose or testcontainers) | Mocked HTTP only |
| `ci` | Tests in GitHub Actions | Service containers PG/Redis | Mocked HTTP only |
| `dev` (Render free tier) | Demo/sandbox | Ephemeral free-tier PG/Redis | Real keys **only if explicitly approved**; default mocked/disabled |
| `prod` | Future, not in Phase 0 scope | Managed PG/Redis with backups | Real keys via secret manager |

Promotion rule: the same image digest moves between environments; config and
secrets differ by environment. No environment-specific code paths.

---

## 3. Runtime Configuration

All configuration is environment-driven (see `LLD.md` §3). Variable names are
documented in `.env.example` (created in Phase 1) with dummy values only.

Required groups:

- Database URL, Redis URL.
- API-key pepper secret (dedicated env var name).
- Provider credentials **by env-var reference** (`credential_ref`), e.g.
  `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` — names fixed in
  Phase 1, values never committed.
- Log level, OTLP endpoint (optional), metrics enablement.

Missing required config ⇒ fail fast at startup with a clear, secret-free error.

---

## 4. Build & Image Notes

- Base: slim Python 3.12 (support 3.11–3.13 per `nemoguardrails==0.25.0`
  `requires_python >=3.11,<3.14`).
- `uv` locked install (`uv.lock` committed); no unpinned installs at runtime.
- **NeMo weight:** `nemoguardrails==0.25.0` hard-depends on `fastembed` and
  `onnxruntime`. Consequences that must be managed:
  - Large image — build once in CI, reuse the digest; do not rebuild per deploy
    on free-tier builders.
  - `fastembed` may download embedding models on first use ⇒ pre-download at
    image build time (build network) or accept and document cold-start latency.
    Never download models from untrusted URLs at runtime.
  - Record image size and cold-start time in the Phase 7 report; they are
    currently **unmeasured**.
- Non-root user; read-only filesystem where practical; healthcheck on
  `GET /health`.

Local sandbox limitation (Phase 0 finding): Docker is not installed in the
Phase 0 environment, so image behaviour is unverified locally and must be
validated in CI (Phase 1).

---

## 5. Render Free-Tier Limits (dev/demo only)

Documented constraints — the dev environment is a demo sandbox, **not**
production:

- Services sleep when idle ⇒ cold starts; first request after idle is slow.
- Free PostgreSQL expires/is limited; data is disposable — never use for real
  tenant data.
- Free Redis capacity/eviction limits rate-limit state reliability.
- No SLA, limited RAM/CPU; NeMo + fastembed footprint may exceed free limits.
  If the image cannot run within limits, the fallback is a local/CI demo —
  recorded honestly, not worked around by removing guardrails.

Production upgrades (paid tiers, managed PG/Redis, HA) require explicit human
approval and are out of Phase 0 scope.

---

## 6. CI/CD (GitHub Actions)

Pipeline (implemented Phase 1, hardened by Phase 7):

1. Lint/format (`ruff`), type check (`mypy`/`ty`).
2. Unit tests (no network, no real keys).
3. Integration tests with PG/Redis service containers.
4. Security tests + `pip-audit` + container scan.
5. Architecture-boundary check (import-linter).
6. Docker build (cached layers); deploy only on green checks.

Branch protection recommendations: require checks 1–6 on `main`, no direct
pushes, review required for guardrail config and ADR changes.

---

## 7. Health, Readiness & Shutdown

| Endpoint | Meaning |
|---|---|
| `GET /health` | Process alive. No dependency checks. |
| `GET /ready` | DB reachable (required from Phase 2; 503 fail-closed), Redis reachable when configured (warning until Phase 6), NeMo config loaded (Phase 3), provider registry loaded. |
| `GET /metrics` | Prometheus scrape (auth-restricted or network-restricted in real deployments). |

Graceful shutdown: stop accepting requests, drain in-flight, close provider
HTTP clients, call `rails.shutdown()` for NeMo-owned transports (injected
gateway models remain gateway-owned and are closed by the gateway), close DB
pool.

---

## 8. Runbooks (minimum)

| Situation | Action |
|---|---|
| Redis down | Spend/token enforcement fails closed automatically; alert fires. Restore Redis; counters rebuild from DB usage aggregates — never silently zero budgets. |
| PostgreSQL down | Auth/policy fail closed (503). Restore DB; verify no usage-write gaps before reopening spend. |
| NeMo error/block spike | Check rail config version and thresholds; deterministic layer still enforced. Roll back config via git (versioned configs). |
| Provider outage | Circuit breaker opens; failover to valid candidates or normalized error. Do not bypass policy to "keep serving". |
| API-key pepper compromise | Revoke affected keys, rotate pepper, reissue keys (hashes invalid after rotation). See `SECURITY.md` §6. |
| Bad deploy | Roll back to previous image digest; DB migrations must be backward-compatible or paired with a down-migration plan reviewed before deploy. |
| Cost-estimate drift | Bump `pricing_versions`; historical records keep their original pricing version. |

---

## 9. Backups & Retention (to finalize before production)

- PostgreSQL backups + restore drills are mandatory before any real tenant data.
- Usage/audit retention periods defined per table (see `LLD.md` §2); no silent
  indefinite retention.
- Redis is not a system of record: losing it must never lose accounting truth.

---

## 10. Explicit Non-Goals for Phase 0

No deployment, no paid resources, no real provider keys, no production data.
This document becomes operational only through Phases 1–7 with measured results.
