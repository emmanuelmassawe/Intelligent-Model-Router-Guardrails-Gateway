# Production-Readiness Report — Phase 7 (2027-01-01)

**Verdict: NOT production-ready.** The gateway is ready for a controlled
dev/demo deployment only. This report states met/unmet criteria plainly;
per PHASE_PLAN, "production-ready" is claimed only if critical
security/reliability/performance criteria are met **and measured**.
Several critical criteria below are unmeasured or unmet in a real
environment, so no such claim is made. The 7 → prod gate requires a
separate explicit decision.

Evidence basis: Phases 1–6 CI runs (latest green: `53133205785` at
`31dc8fb`), Phase 7 validation at the same commit (EVALUATION.md
"Phase 7 Measured Results"). Sandbox limits apply throughout: no Docker
daemon, Python 3.11.2 only, 2 CPU / 4 GB RAM, SQLite locally,
PostgreSQL 16 (CI) for migrations, FakeRedis for limiter semantics, stub
provider/judge — **no real provider keys or traffic anywhere**.

## Met and measured (in the environments above)

| Criterion | Evidence |
|---|---|
| AuthN/Z: peppered HMAC keys, scopes, expiry/revocation, constant-time compare | Phase 2 integration tests; `hmac.compare_digest` (`app/core/security.py`) |
| Policy before any provider call (allowlist/size/budget) | Mock-call-count assertions; Phase 6 live spend/token denials from PostgreSQL aggregates |
| Tenant isolation (API, repository, rate-limit keys, usage listing) | Phase 2 + Phase 6 tests |
| Guardrails: deterministic + NeMo self-check, fail-open/closed semantics | 36/36 harness (FP=0/FN=0) — **stub judge**, see unmet below |
| Routing policy compliance (Layer A always wins) | 600-combination oracle 100%; classifier 26/26 seed baseline |
| Provider adapters: normalized errors, SSRF guard, no client URLs | Phase 5 contract matrix (fake transport) |
| Reliability: bounded retries, circuit breaker, Layer-A-only failover, timeouts | Phase 6 failure-injection tests |
| Rate limiting incl. Redis-down fail-open/closed matrix | Phase 6 tests (FakeRedis Lua semantics; in-memory mirror) |
| Idempotent usage accounting; tenant-scoped `GET /v1/usage` | Phase 6 tests; unique `request_id` |
| Observability: metrics families, audit trails, redaction | Phase 6 canary tests (metrics + persisted metadata) |
| CI: lint/types/boundaries/tests on 3.11+3.12, Alembic on PG16, Docker build | Runs through `53133205785` |
| Dependency audit (runtime) | pip-audit: clean except 1 waiver below |

## Unmet / not measured (blocking any production claim)

| Criterion | Status and what is needed |
|---|---|
| Real provider quality & keys | **Unmeasured.** No real keys used by design. E2E quality/cost/latency with OpenAI/Gemini/Anthropic/custom requires approved keys + spend limits, then re-run contract + eval suites against live endpoints. |
| NeMo judge quality with a real model | **Unmeasured.** 36/36 used the deterministic stub judge (a test double). Real self-check model quality, latency and cost must be measured (EVALUATION §3) before trusting rail decisions. |
| Performance under load | **Target missed under concurrency locally.** PRD gateway-added p95 < 150 ms held only at concurrency 1 (85 ms NeMo-on); ≥10 collapsed on SQLite single-writer lock (see EVALUATION Phase 7). Re-measure on PostgreSQL 16 + Redis 7 at target concurrency; fix NeMo-on errors (3–7/150 at c≥10) first. |
| Multi-instance behaviour | **Not designed-in yet.** Circuit state is in-process (Phase 6 deviation note); >1 replica needs shared breaker state (Redis) and re-validation. |
| Container scan | **Waived (written waiver).** No image is published to a registry yet; CI builds `python:3.12-slim` by tag. Before publishing: pin base by digest, run a scanner (e.g. Trivy) in CI, promote by digest only. |
| `pillow` CVE-2026-137940 | **Waived (written waiver).** Transitive via pinned `nemoguardrails==0.25.0 → fastembed`; no fix released upstream (pip-audit, 2027-01-01). Pillow codecs are not exercised by the text-only rail configuration. CI enforces `--ignore-vuln CVE-2026-137940` so any *new* finding still fails the build. Revisit on every nemoguardrails/pillow bump. |
| `pytest` PYSEC-2026-1845 (dev-only) | Tracked, not waived for runtime: pytest is excluded from the image (`--no-dev`). Upgrade dev dependency when convenient; never ship dev deps in the image. |
| Deployment execution | **Not executed.** No Render (or any) deploy was performed: no approval, credentials, or paid resources (project rule). DEPLOYMENT.md §5 documents free-tier limits; §4 documents digest promotion once a registry is approved. Fallback demo path is local/CI. |
| Backups / restore drill | **Documented, not drilled** (DEPLOYMENT.md §9). Mandatory with a real PostgreSQL before any real tenant data; retention periods still to be set per table. |
| Secrets management | Env-var based only. A secret manager + rotation runbook must be wired per environment before production keys exist. |
| TLS / edge | Assumed platform proxy terminates TLS (DEPLOYMENT.md §1); `/metrics` must be network-restricted at the edge (noted in API_SPEC §3.4). Unverified — no deployment exists. |
| Long-run stability / soak | **Unmeasured.** No multi-hour runs; memory behaviour of NeMo/fastembed/onnxruntime under sustained load unknown. |
| Catalog prices/quality | Registry fixtures, labelled estimates. Verify against provider price lists before any cost-based routing is trusted with real spend. |

## Promotion path (when the 7 → prod decision is taken)

1. Approve registry + pin `python:3.12-slim` by digest; add container
   scan to CI; publish image, promote **by digest** dev → prod.
2. Provision managed PostgreSQL 16 + Redis 7; run backup/restore drill.
3. Re-run load harness (consider locust/k6 then) on PostgreSQL/Redis;
   fix NeMo-on load errors; only then evaluate the 150 ms p95 target.
4. Approve real provider keys (least-privilege, spend-capped); measure
   judge quality + adapter behaviour live; verify catalog prices.
5. Decide multi-instance strategy (shared circuit state) or run
   single-instance with documented limits.
6. Re-issue this report with measured evidence; only then may
   "production-ready" be claimed.
