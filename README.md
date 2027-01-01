# Intelligent Model Router & Guardrails Gateway

A provider-independent AI infrastructure gateway: one API key, one
OpenAI-compatible API, centralized tenant policy, deterministic + NeMo
Guardrails input/output enforcement, explainable hybrid routing across
multiple LLM providers, usage/estimated-cost accounting, and full
observability. Architecture: modular monolith (Python + FastAPI).

> **Status (2027-01-01): Phase 2 — Gateway Core (implemented, awaiting
> review).** Phase 0 design documents (`agent.md`, `PRD.md`, …) are
> approved drafts in this repository. Phase 2 adds authentication, tenant
> isolation, and the policy-before-call request path against a stub
> provider — still no guardrails (Phase 3), routing (Phase 4), real
> providers (Phase 5), deployment, real provider keys, or readiness claims.

## What's implemented (Phases 1–2)

- Phase 1 foundation: `uv`-locked tooling (`ruff`, strict `mypy`, `pytest`,
  import-linter boundary contracts), Dockerfile (non-root), dev
  `docker-compose.yml` (PostgreSQL 16 + Redis 7), GitHub Actions CI.
- Phase 2 gateway core:
  - Authentication: peppered HMAC API keys (non-secret prefix + hash only),
    scopes, expiry/revocation, audit event on every auth outcome.
  - Tenant isolation + policy engine evaluated **before** any provider
    call (provider/model allowlists, size/context limits, budget rule);
    denials are audited and asserted in tests via a recording stub.
  - `POST /v1/chat/completions` against a deterministic **stub** provider
    (normalized OpenAI-compatible envelope + `gateway` metadata),
    policy-filtered `GET /v1/models`, real `GET /ready` database check
    (fail-closed 503), request-id middleware, public error envelope.
  - PostgreSQL models/repositories + Alembic migration for `tenants`,
    `api_keys`, `tenant_policies`, `audit_events`; dev seed script
    (`scripts/seed_dev.py`) prints a one-time local key.
- Still to come by design: guardrails/NeMo (Phase 3), hybrid router
  (Phase 4), real provider adapters (Phase 5), reliability/rate-limit/
  usage accounting (Phase 6). `nemoguardrails==0.25.0` is installed in
  Phase 3, not before (ADR-0004).

Verified on Python 3.11.2 (2027-01-01): ruff/mypy/import-linter clean,
**86 tests passed**, Alembic Phase 2 migration on empty SQLite, and a
seed-script → uvicorn smoke test (401 unauthenticated, 200 with the seeded
key). GitHub Actions run `53123338756` passed fully: Python 3.11 + 3.12
matrices (incl. Alembic on PostgreSQL 16) and the Docker image build. This
sandbox has no Docker daemon or Python 3.12, so those items are verified
via CI rather than locally.

## Development quickstart

Prerequisites: Python 3.11–3.13 (3.12 target) and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync                                   # locked install into .venv
uv run pytest                             # foundational tests
uv run uvicorn app.main:app --reload      # skeleton API on :8000 (/health)
```

Local end-to-end (dev database + seeded key, Phase 2):

```bash
docker compose up -d                      # PostgreSQL 16 + Redis 7 (dev only)
cp .env.example .env                      # dummy local values only
DATABASE_URL=postgresql+psycopg://gwg:devonly_local_change_me@localhost:5432/gwg \
  uv run alembic upgrade head
uv run --env-file .env python scripts/seed_dev.py   # prints a one-time API key
uv run --env-file .env uvicorn app.main:app --reload
curl -X POST localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer <seeded-key>" -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Habari"}]}'
```

Quality gates (same commands as CI):

```bash
uv run ruff check app tests migrations
uv run ruff format --check app tests migrations
uv run mypy app tests
uv run lint-imports
uv run pytest
```

Note: `nemoguardrails==0.25.0` is intentionally **not** installed yet — it is
a Phase 3 dependency (see ADR-0004), avoiding its heavy `fastembed`/
`onnxruntime` footprint until the guardrails engine is built.

## Phase 0 documents

| Document | Contents |
|---|---|
| [`agent.md`](agent.md) | Master engineering plan (governing) |
| [`AGENTS.md`](AGENTS.md) | Project engineering rules & technology baseline |
| [`PRD.md`](PRD.md) | Product requirements FR-01…FR-10, goals, risks |
| [`HLD.md`](HLD.md) | High-level architecture & trade-offs |
| [`LLD.md`](LLD.md) | Interfaces, database schema, config, error model |
| [`SECURITY.md`](SECURITY.md) | Threat model & controls |
| [`EVALUATION.md`](EVALUATION.md) | Measurement plan (no fabricated results) |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | Environments, Render free-tier limits, runbooks |
| [`API_SPEC.md`](API_SPEC.md) | HTTP contract (Phase 2 endpoints implemented; rest by phase) |
| [`PHASE_PLAN.md`](PHASE_PLAN.md) | Phases 0–7 roadmap & acceptance criteria |
| [`docs/architecture-diagram.md`](docs/architecture-diagram.md) | Consolidated Mermaid diagrams |
| [`docs/adr/`](docs/adr/) | Architecture Decision Records (0000 template, 0001–0008) |

## Next step

Human review of the Phase 2 gateway core. Phase 3 (Guardrails Engine:
deterministic validators + NeMo in-process rails, security datasets,
evaluation harness) starts only after approval — see the gate table in
`PHASE_PLAN.md`.

## License

MIT — see [`LICENSE`](LICENSE).
