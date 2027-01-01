# Intelligent Model Router & Guardrails Gateway

A provider-independent AI infrastructure gateway: one API key, one
OpenAI-compatible API, centralized tenant policy, deterministic + NeMo
Guardrails input/output enforcement, explainable hybrid routing across
multiple LLM providers, usage/estimated-cost accounting, and full
observability. Architecture: modular monolith (Python + FastAPI).

> **Status (2027-01-01): Phase 7 — Validation & Deployment (implemented,
> awaiting the 7 → prod decision).** Phase 0 design documents
> (`agent.md`, `PRD.md`, …) are approved drafts in this repository.
> Phase 7 completes the validation programme: full suites recorded,
> a measured load report (sandbox/SQLite limits stated plainly),
> pip-audit in CI, and a production-readiness report whose verdict is
> **not production-ready** (dev/demo only) — see `READINESS.md`. No real
> keys used anywhere in development or tests; nothing is deployed.

## What's implemented (Phases 1–7)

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
- Phase 3 guardrails engine:
  - Deterministic validators (always first, NeMo-independent): prompt-
    injection phrases (EN+SW), embedded-secret blocking, PII redaction
    (email/phone/card, fully grouped TZ numbers), size limits.
  - NeMo Guardrails `0.25.0` self-check input/output rails
    (`configs/nemo/`, versioned) with the gateway's own routed provider
    injected as the safety model — NeMo never owns generation/credentials
    (ADR-0004 incl. Phase 3 amendment). NeMo build/judge failure fails
    closed per rail by default (`GUARDRAILS_FAIL_CLOSED`).
  - Every guardrail decision audited in `audit_events` as SHA-256 digest
    + finding codes only (never raw prompts); `/ready` reports the NeMo
    build state (`ok`/`disabled`/`error`).
  - Labelled EN+SW security datasets + harness
    (`tests/security/`, `scripts/evaluate_guardrails.py`): measured
    36/36 wired-pipeline cases correct, FP/FN 0 per language — with the
    stub judge this measures wiring + the rule layer, **not** real-model
    quality (see `EVALUATION.md`).
- Phase 4 hybrid router:
  - Layer A (mandatory, deterministic): catalog survivors filtered by
    tenant provider/model allowlists → capabilities (incl. structured
    output, vision, tools) → context window → privacy blocks. No survivor
    ⇒ normalized denial; explicit unknown model ⇒ 404.
  - Layer B (advisory): EN+SW rules classifier (category + complexity +
    confidence) and strategy ranking (`balanced`/`cost`/`latency`/
    `quality`/`fixed`) over survivors only; ties break by model id.
  - Capability-registry catalog (`app/routing/catalog.py`, stub-only until
    Phase 5); `/v1/models` is catalog-derived and policy-filtered.
  - Routing decision log in `audit_events` (`event_type=routing`):
    category/strategy/scores/fallbacks/estimated cost — codes only, no raw
    prompts. Decisions are replayable (same input+config ⇒ same decision).
  - Measured (EVALUATION.md Phase 4): 600-combination compliance property
    suite 100% Layer-A-valid; classifier baseline 26/26 on the seed
    routing dataset (diagonal confusion matrix — seed-set limitation
    recorded; LLM classifier gate stays closed per ADR-0005).
- Phase 5 provider adapters:
  - One OpenAI-compatible core (`app/providers/openai_compatible.py`) for
    OpenAI, Gemini, Anthropic, and custom endpoints; subclasses set base
    URL/models/capabilities. Adapters build only when their server-env
    key/config exists (`OPENAI_API_KEY`, `GEMINI_API_KEY`,
    `ANTHROPIC_API_KEY`, `CUSTOM_PROVIDER_*`); routing catalog picks the
    models up automatically.
  - Pre-call validation (unknown model, unsupported `response_format`),
    normalized upstream errors (429/4xx/malformed → 502 `provider_error`,
    5xx/connect → 503, timeout → 504), SSRF-guarded base URLs (https,
    loopback-http only, no credentials-in-URL, redirects never followed).
  - Contract tests per adapter against a fake transport (no network, no
    real keys): full status/timeout/malformed matrix + payload/header
    shape; catalog price/quality figures are labelled registry fixtures
    to verify before production (Phase 6 owns priced accounting).
- Phase 6 reliability & observability:
  - Bounded execution (`app/reliability`): retry policy (2 attempts per
    candidate, 4 total, capped exponential backoff, opt-in jitter),
    per-provider circuit breaker (CLOSED/OPEN/HALF_OPEN, one trial),
    per-attempt timeouts, failover over router-validated candidates only.
    Every attempt is audited (codes/latency only).
  - Request rate limiting (`app/rate_limiting`): atomic Redis Lua sliding
    window per tenant + API key; Redis outage fails open (degraded) for
    normal tenants, closed for high-risk tenants (SECURITY §4). In-memory
    mirror when `REDIS_URL` is unset.
  - Usage accounting (`app/usage`, migration `a7c4e9d2b5f1`): idempotent
    on `request_id`, estimated costs labelled with `pricing_version`;
    `GET /v1/usage` (own tenant, `from`/`to`/`limit`/cursor). Month
    totals from PostgreSQL feed policy spend/token-budget denials.
  - Observability (`app/observability`): dependency-free Prometheus-text
    registry at `GET /metrics` (HLD §9 families, fixed-vocabulary labels),
    Grafana dashboard + alert rules as code; canary redaction tests prove
    no prompts/secrets in telemetry or persisted metadata.
- Phase 7 validation & deployment:
  - Load harness (`scripts/load_test.py`, asyncio/httpx) measured on the
    dev sandbox: PRD gateway-added p95 < 150 ms holds only at concurrency
    1; ≥10 collapses on the SQLite single-writer lock (PostgreSQL
    re-measure required). Cold boot 1.45 s (NeMo on) / 0.82 s (off).
  - `pip-audit` gate on runtime deps in CI (one written waiver:
    pillow CVE-2026-137940, no upstream fix).
  - `READINESS.md`: met/unmet production criteria — verdict **not
    production-ready**; Docker image builds in CI (not published, no
    registry approved); no Render deploy performed (documented path
    only, DEPLOYMENT.md §5).
- Still to come by design: the 7 → prod gate — registry/digest promotion,
  managed PG/Redis, real-key measurement, backup drill (see the
  promotion path in `READINESS.md`).

Verified on Python 3.11.2 (2027-01-01): ruff/mypy/import-linter clean,
**260 tests passed**, guardrails evaluation harness 36/36 (stub judge —
see limitations in `EVALUATION.md`), routing compliance suite 100% +
classifier baseline 26/26 (seed dataset), Alembic migrations on empty SQLite,
and a seed-script → uvicorn smoke test (401 unauthenticated, 200 with the
seeded key, 403 `guardrail_blocked` on injection). GitHub Actions runs
`53123338756` (Phase 2), `53127088238` (Phase 3), `53127710621`
(Phase 4), `53130018458` (Phase 5), `53133205785` (Phase 6) and `53140992650` (Phase 7, incl. pip-audit) passed fully: Python 3.11 + 3.12 matrices (incl. Alembic on
PostgreSQL 16 in the Phase 2 run)
and the Docker image build. This sandbox has no Docker daemon or Python
3.12, so those items are verified via CI rather than locally.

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
uv run ruff check app tests migrations scripts
uv run ruff format --check app tests migrations scripts
uv run mypy app tests
uv run lint-imports
uv run pytest
uv run python scripts/evaluate_guardrails.py   # labelled guardrails eval (JSON summary)
uv run python scripts/evaluate_routing.py      # routing classifier baseline (confusion matrix)
```

`nemoguardrails==0.25.0` is installed (ADR-0004, Phase 3) with its heavy
CPU deps (`fastembed`/`onnxruntime`); the Phase 3 configs deliberately do
not enable the jailbreak-heuristics endpoint or GLiNER-PII (see
`configs/nemo/README.md`).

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
| [`READINESS.md`](READINESS.md) | Phase 7 production-readiness report (verdict: not production-ready) |
| [`docs/architecture-diagram.md`](docs/architecture-diagram.md) | Consolidated Mermaid diagrams |
| [`docs/adr/`](docs/adr/) | Architecture Decision Records (0000 template, 0001–0008) |

## Next step

Human decision at the 7 → prod gate: review `READINESS.md` (verdict:
not production-ready) and decide whether to fund the promotion path
(registry, managed PostgreSQL/Redis, real-key measurement, backup
drill) or keep the gateway at dev/demo stage — see the gate table in
`PHASE_PLAN.md`.

## License

MIT — see [`LICENSE`](LICENSE).
