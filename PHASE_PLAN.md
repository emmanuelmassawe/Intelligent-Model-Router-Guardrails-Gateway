# PHASE_PLAN — Implementation Roadmap & Acceptance Criteria

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Governing plan:** `agent.md` §17–§20. **Rule:** no phase starts without
explicit human approval of the previous phase; phases are not auto-chained.

---

## Phase 0 — Discovery & Architecture (current)

**Objective:** Produce approvable design; write no application code.
**Dependencies:** Upstream NeMo research, environment inspection.

| # | Deliverable | Status |
|---|---|---|
| 1 | `PRD.md` (FR-01…FR-10, NFR proposals, risks) | ✅ Draft v0.1 |
| 2 | `HLD.md` (context, lifecycle, modules, trade-offs §11) | ✅ Draft v0.1 |
| 3 | `LLD.md` (interfaces, schema, config, error model) | ✅ Draft v0.1 |
| 4 | `SECURITY.md` (threat model T01–T17, fail-closed policy) | ✅ Draft v0.1 |
| 5 | `EVALUATION.md` (datasets, compliance metrics, gates) | ✅ Draft v0.1 |
| 6 | `DEPLOYMENT.md` (topology, Render limits, runbooks) | ✅ Draft v0.1 |
| 7 | `API_SPEC.md` (contract, errors, versioning) | ✅ Draft v0.1 |
| 8 | `AGENTS.md` (engineering rules, tech baseline) | ✅ Draft v0.1 |
| 9 | `docs/adr/` 0000 template + 0001…0008 | ✅ Draft v0.1 |
| 10 | `PHASE_PLAN.md` (this file) | ✅ Draft v0.1 |
| 11 | Architecture diagram (`docs/architecture-diagram.md`, mirrors in HLD) | ✅ Draft v0.1 |

Environment findings recorded: Python 3.11.2 (supported by
`nemoguardrails==0.25.0`), no Docker daemon locally, no project dependencies
installed, no application code/tests yet. Compatibility research outcome:
in-process `Guardrails` + injected `LLMModel` + `check_async` (ADR-0004).

**Phase 0 acceptance (met by the drafts above, pending human approval):**
complete documentation set; alternatives/trade-offs recorded (HLD §11 +
ADRs); open questions listed (HLD §12); **stop and request approval.**

---

## Phase 1 — Project Foundation

**Objective:** Clean, reproducible skeleton. No business logic.
**Status (2027-01-01):** Implemented — awaiting human review. Verified locally
on Python 3.11.2: `uv sync --frozen`, ruff clean, mypy (strict, `app/`) clean,
import-linter 3/3 kept, 28 tests passed, Alembic baseline applies on empty
SQLite, live uvicorn `/health` smoke OK. GitHub Actions run `53120209882`
passed fully: Python 3.11 + 3.12 jobs (incl. Alembic on PostgreSQL 16) and
the Docker image build. The sandbox has no Docker daemon or Python 3.12, so
those items are verified via CI. (First CI run caught a Dockerfile
HEALTHCHECK parse error; fixed in `a778d2d`.)
**Dependencies:** Phase 0 approval (granted: "nenda phase 1").
**Expected files:** `pyproject.toml`/`uv.lock`, `Dockerfile`, `docker-compose`
(dev PG/Redis), `app/` skeleton per HLD §3, Alembic setup, `ruff`/`mypy`
config, CI workflow, `tests/{unit,integration,security,evaluation}` scaffolding,
`.env.example`, import-linter contracts.

**Acceptance criteria (testable):**
- [x] `uv sync` + Docker build succeed from a clean checkout; image runs as non-root.
      (✅ `uv sync --frozen` local on Python 3.11; ✅ Docker build in CI run
      `53120209882` — no Docker daemon in the sandbox, so CI is the verifier.
      Non-root `app` user in the Dockerfile by construction.)
- [x] Lint + type check + smoke unit tests pass in CI on Python 3.11 and 3.12.
      (✅ local on 3.11; ✅ CI matrix 3.11 + 3.12 in run `53120209882`.)
- [x] Architecture-boundary check (import-linter) runs in CI and passes on the skeleton.
      (✅ local 3/3 contracts kept; ✅ in CI run `53120209882`.)
- [x] Migrations apply from empty DB; health endpoint responds (skeleton OK).
      (✅ Alembic baseline on empty SQLite locally + integration test; ✅ on
      real PostgreSQL 16 in CI. `/health` ✅ via TestClient and live uvicorn;
      `/ready` is an honest 503 until Phase 2.)

## Phase 2 — Gateway Core

**Objective:** Authenticated, tenant-scoped request path with policy before any model call.
**Status (2027-01-01):** Implemented — awaiting human review. Local: ruff/mypy
(strict)/import-linter clean, **86 tests passed**, Alembic Phase 2 migration
on empty SQLite + PostgreSQL 16 (CI), seed-script → uvicorn smoke OK
(401 bila key, 200 kwa key). CI run `53123338756` passed fully (3.11+3.12,
Docker build). Boundaries: spend/rate *counters* are Phase 6 (the engine
already fails closed on unknown spend state when a limit is set); routing
and real providers are Phases 4–5, guardrails Phase 3 — the Phase 2 chat
path uses the deterministic stub provider.
**Dependencies:** Phase 1 (approval granted: "nenda phase 2").
**Expected files:** `app/core`, `app/database`, `app/auth`, `app/tenants`,
`app/policies`, `app/api/v1` (health/ready, chat stub with mocked provider),
error-model mapping.

**Acceptance criteria:**
- [x] Valid key ⇒ request proceeds; wrong/revoked/expired key ⇒ 401 + audit event.
      (✅ integration tests incl. audit rows for missing/invalid/revoked/expired;
      seeded-key uvicorn smoke: 401 bila key, 200 nayo.)
- [x] Tenant policy violation (provider/model/budget/size) ⇒ 403 **before** any provider call (asserted in tests with mock provider call-count = 0).
      (✅ provider/model/size/context denials assert stub calls == 0; budget
      rule unit-tested incl. fail-closed unknown-spend — live spend counters
      are Phase 6.)
- [x] Cross-tenant data access fails at API + repository layers (T02 tests).
      (✅ `/v1/models` policy-filtered per tenant (API layer); tenant-scoped
      repository listing returns only the owner's keys (repository layer).)
- [x] No plaintext keys anywhere (DB, logs) — secret-leakage test passes.
      (✅ DB stores prefix + peppered HMAC only; full-key scan of stored
      fields and audit metadata clean; keys never logged.)

## Phase 3 — Guardrails Engine

**Objective:** Deterministic validators + NeMo in-process rails (input/output).
**Dependencies:** Phase 2; NeMo pinned `0.25.0` with contract tests (ADR-0004).
**Expected files:** `app/guardrails` (+adapter), versioned NeMo configs under
`configs/nemo/`, `tests/security/` labelled sets, evaluation harness.

**Acceptance criteria:**
- [x] Legitimate fixtures pass; injection/jailbreak/PII fixtures blocked or modified per policy — per-policy compliance reported (EVALUATION §3), FP/FN per language.
      (✅ 36 labelled cases (EN+SW, input+output) all classified as expected;
      deterministic layer exact, NeMo side stub-judge wiring-level — see
      EVALUATION.md Phase 3 results + limitations. CI run `53127088238`
      green: Python 3.11 + 3.12, Docker build.)
- [x] NeMo disabled/error ⇒ deterministic layer still enforces; affected rail class fails closed.
      (✅ `GUARDRAILS_ENABLED=false` disables NeMo only — deterministic
      validators still block/redact; judge/build failures with NeMo required
      yield `error` outcomes that block under default
      `GUARDRAILS_FAIL_CLOSED=true`, or pass with a warning when set false.)
- [x] Guardrail decisions persisted as digests only (no raw prompts).
      (✅ `audit_events` guardrail rows carry SHA-256 digest, chars, finding
      codes, rail names — asserted leak-free in integration tests.)

## Phase 4 — Intelligent Router

**Objective:** Layer A deterministic routing + Layer B rules classifier.
**Dependencies:** Phases 2–3 (policy + guardrails before routing).
**Expected files:** `app/routing`, model capability registry, routing decision log.

**Acceptance criteria:**
- [x] Policy-compliance suite: **100%** of decisions/fallbacks Layer-A-valid (any violation fails CI).
      (✅ Seeded property suite, 600 generated catalog/policy/request
      combinations vs an independent Layer-A oracle — 100% compliant;
      `tests/unit/test_policy_compliance_routing.py`.)
- [x] Same input+config ⇒ identical decision (replay test).
      (✅ Engine replay (5×) + API-level identical routing audit metadata;
      only measured `routing_latency_ms` excluded.)
- [x] Rules-classifier baseline measured on `routing` dataset (confusion matrix in report).
      (✅ 26 labelled EN+SW cases: accuracy 26/26, diagonal confusion
      matrix — seed-set baseline, limitations in EVALUATION.md Phase 4.
      CI run `53127710621` green: Python 3.11 + 3.12, Docker build.)

## Phase 5 — Provider Integration

**Objective:** OpenAI, Gemini, Anthropic, custom OpenAI-compatible adapters.
**Dependencies:** Phase 4 (router consumes capability registry).
**Expected files:** `app/providers/*`, per-adapter contract tests (mocked HTTP).

**Acceptance criteria:**
- [x] Contract tests pass per adapter: success, 429, 5xx, timeout, malformed, unsupported-parameter ⇒ explicit normalized error.
      (✅ Parametrized matrix over OpenAI/Gemini/Anthropic/custom with a fake
      transport: 200/429/401/403/404/302/5xx status mapping, transport
      timeout + connect failure, malformed JSON/shape — all normalized to
      the gateway error model, upstream bodies/keys never leaked.)
- [x] Capability validation rejects unsupported feature requests before any call.
      (✅ Unknown model and unsupported `response_format` raise pre-call
      with zero transport calls — asserted per adapter; Anthropic declares
      structured output unsupported.)
- [x] No real provider keys used in tests; no client-supplied URLs accepted (SSRF tests).
      (✅ Fake keys + fake transport only. Base-URL validation: https
      required (http loopback-only), credentials-in-URL rejected,
      redirects never followed; client `base_url` field rejected by the
      request schema before any provider call. CI run `53130018458`
      green: Python 3.11 + 3.12, Docker build.)

## Phase 6 — Reliability & Observability

**Objective:** Bounded retry/circuit/failover, Redis limits, accounting, metrics/traces/audit.
**Dependencies:** Phases 4–5.
**Expected files:** `app/reliability`, `app/rate_limiting`, `app/usage`,
`app/observability`, Grafana dashboard definitions (as code/config).

**Acceptance criteria:**
- [x] Failure-injection: retries bounded, breaker opens/half-opens/closes, failover only to valid candidates.
      (✅ Scripted-adapter failure injection: retry bounds per candidate and
      total (2/4 default, capped backoff, opt-in jitter), breaker
      CLOSED→OPEN→HALF_OPEN→CLOSED lifecycle + failed-trial re-open,
      failover walks only the router's Layer-A-valid candidate list,
      per-attempt timeouts normalized to 504, every attempt audited.
      Circuit-open providers are excluded at routing Layer A via the
      reliability snapshot (same snapshot ⇒ same decision).)
- [x] Redis-down behaviour matches SECURITY §4 table (spend fails closed).
      (✅ Request-rate limiting fails open (degraded) for normal tenants
      and closed (503) for high-risk tenants on Redis outage; spend/token
      budgets read PostgreSQL aggregates and never depend on Redis —
      fail-closed `budget_state_unknown` preserved. Redis Lua sliding
      window per tenant+key with an in-memory mirror for dev/test.)
- [x] Usage + estimated cost recorded idempotently; queryable via `GET /v1/usage`.
      (✅ `usage_records` with unique `request_id` (savepoint-guarded
      idempotent write, migration `a7c4e9d2b5f1`); costs are labelled
      estimates (`pricing_version`, unknown model ⇒ 0). `GET /v1/usage`
      is tenant-scoped by construction with `from`/`to`/`limit`/keyset
      cursor. Output-blocked completions are still metered. Live month
      totals feed policy spend/token-budget denials before provider calls.)
- [x] Dashboards/alerts exist for the HLD §9 metric families; no secrets/prompts in telemetry (redaction test).
      (✅ Dependency-free Prometheus-text registry at `GET /metrics`
      (gateway/routing/guardrail/provider/circuit/usage families,
      fixed-vocabulary labels), Grafana dashboard + alert rules as code
      in `app/observability/`. Canary redaction tests prove prompts/keys
      appear in neither metrics nor persisted audit/usage metadata.
      Local: **257 tests passed**, ruff/mypy/import-linter clean;
      seed→uvicorn smoke (chat 200, usage row matches `request_id`,
      metrics render). CI run `53133205785` green: Python 3.11 + 3.12,
      Docker build.)

## Phase 7 — Validation & Deployment

**Objective:** Full validation + demo deployment + honest readiness report.
**Dependencies:** Phase 6.
**Expected files:** load-test scripts + report, security-suite results,
`DEPLOYMENT.md` runbook updates, production-readiness report.

**Acceptance criteria:**
- [x] Full unit/integration/security/evaluation suites pass (actual results recorded).
      (✅ 260 pytest passed (incl. load-harness unit tests); guardrail
      harness 36/36 FP=0/FN=0; routing harness 26/26; ruff/mypy/
      import-linter clean; Alembic on SQLite + PostgreSQL 16 (CI).
      Recorded in EVALUATION.md "Phase 7 Measured Results".
      CI run `53140992650` green (3.11 + 3.12 incl. pip-audit, Docker).)
- [x] Load report includes environment, dataset, concurrency, warm/cold, limitations (EVALUATION §6).
      (✅ `scripts/load_test.py` (asyncio/httpx; locust/k6 deferred with
      rationale). Sandbox 2 CPU/4 GB, SQLite, stub: PRD p95<150ms target
      met only at concurrency 1 (85ms NeMo-on); ≥10 collapses on the
      SQLite single-writer lock (0 errors NeMo-off; 3–7/150 on). Cold
      boot 1.45s on / 0.82s off. Full tables + limitations in
      EVALUATION.md Phase 7 section — explicitly not a PG measurement.)
- [x] Docker image promoted by digest; Render dev deploy (if approved) documented with free-tier limitations.
      (✅/documented: image builds green in CI but is **not published**
      (no registry approved) — digest-promotion procedure written in
      DEPLOYMENT.md §4; container scan + pillow CVE waived in writing in
      READINESS.md. Render deploy **not performed** (no approval/
      credentials; project rule) — free-tier limits + fallback demo path
      documented in DEPLOYMENT.md §5.)
- [x] Readiness report states met/unmet criteria plainly — **"production-ready" is claimed only if critical security/reliability/performance criteria are met and measured.**
      (✅ `READINESS.md`: verdict **NOT production-ready** (dev/demo only).
      Met-and-measured vs unmet/unmeasured tables (real-provider quality,
      real judge quality, PG load, multi-instance, scans, backups drill,
      TLS/secrets/soak) with a concrete promotion path. The 7 → prod gate
      remains a separate explicit decision.)

---

## Gate Summary

| Gate | Requires | Approver action |
|---|---|---|
| 0 → 1 | Phase 0 docs complete (this plan) | Explicit approval to start Phase 1 |
| 1 → 2 | Clean build, CI green, boundaries enforced | Approval |
| 2 → 3 | Auth + policy-before-call proven | Approval |
| 3 → 4 | Guardrail compliance report reviewed | Approval |
| 4 → 5 | 100% routing policy compliance | Approval |
| 5 → 6 | Adapter contract tests pass | Approval |
| 6 → 7 | Failure/observability acceptance met | Approval |
| 7 → prod | Readiness report with measured evidence | Separate explicit decision; not implied by Phase 7 alone |
