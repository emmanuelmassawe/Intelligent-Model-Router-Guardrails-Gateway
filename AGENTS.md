# AGENTS.md — Project Engineering Rules

**Project:** Intelligent Model Router & Guardrails Gateway
**Architecture:** Modular Monolith (Python + FastAPI)
**Guardrails:** NVIDIA NeMo Guardrails (pinned `nemoguardrails==0.25.0`)
**Status:** Phase 7 — Validation & Deployment (implemented; 7 → prod gate pending — see READINESS.md)

This file is the project-specific companion to `agent.md`. Where the two
disagree, `agent.md` (the master plan) wins, and the discrepancy must be raised
with the human owner before either is changed.

---

## 1. Working Agreement

1. **Architecture before code.** Every phase starts with an objective,
   dependencies, decisions, and acceptance criteria. No application code in
   Phase 0.
2. **Incremental delivery.** One logical module at a time. Run the relevant
   tests after each module. Report failures honestly.
3. **Approval gates.** Do not start a new phase without explicit human approval.
   Phase 0 ends with a written summary and a request for approval.
4. **No fabricated results.** Never invent benchmark numbers, test results,
   coverage, or production-readiness claims. If a measurement was not run, say
   so.
5. **No silent architecture changes.** Document deviations in an ADR and get
   approval before implementing them.
6. **No secrets.** Never commit API keys, tokens, passwords, or real tenant
   data. Use `.env.example` + secret managers. Scan before every commit.
7. **No paid resources.** Do not create paid cloud resources, GPUs, or real
   provider API keys without explicit approval.
8. **Explain decisions.** For every significant technology choice, record
   selected option, alternatives, reasons, cost, complexity, security,
   reliability, operational burden, and migration path in `docs/adr/`.
9. **Security is independent of the model.** Deterministic validation and
   policy enforcement must work even if NeMo or the LLM is unavailable.
10. **No destructive operations** without explicit approval.

---

## 2. Phase Workflow

At the **start** of each phase, publish:
- Objective.
- Dependencies (internal and external).
- Architectural decisions and trade-offs.
- Acceptance criteria (testable).
- Expected files.

During implementation:
- One module at a time.
- Explain important changes.
- Run relevant tests.
- Report failures and known technical debt.

At the **end** of each phase:
- Summary of completed work.
- Modified files.
- Tests run and **actual** results.
- Known limitations.
- Remaining risks.
- Request approval before the next phase.

---

## 3. Definition of Done (per module)

A module is done only when all of the following are true:
- [ ] Interfaces and schemas are documented before implementation.
- [ ] Unit tests exist and pass.
- [ ] Security-relevant behaviour has a security test.
- [ ] No hardcoded secrets or tenant-specific values.
- [ ] Logging never emits API keys, auth headers, or unredacted prompts.
- [ ] Errors are normalized and mapped to the public API error model.
- [ ] Metrics/tracing hooks are present where the request path is hot.
- [ ] README/docstrings explain non-obvious behaviour.
- [ ] Architecture boundaries are enforced by tests or import-linter.

---

## 4. Technology Baseline (Phase 0 findings)

| Concern | Decision | Rationale / evidence |
|---|---|---|
| Language runtime | Python **3.12** target; support **3.11–3.13** | `nemoguardrails==0.25.0` requires `>=3.11,<3.14`; `fastembed` and `onnxruntime` require `>=3.11`. Local sandbox is 3.11.2, so CI must test 3.11 and 3.12. |
| Guardrails library | `nemoguardrails==0.25.0` | Current stable on PyPI and GitHub (`NVIDIA-NeMo/Guardrails`, default branch `develop`). |
| Guardrails API | `Guardrails` + `IORails` engine, `check_async()` for input/output rails | `LLMRails` is deprecated in 0.25 (removal no earlier than 0.27). `check_async` runs rails without forcing NeMo to own generation. |
| NeMo models | Application-owned `LLMModel` injected into `Guardrails` | Keeps routing, provider selection, failover, and accounting inside the gateway. |
| Web framework | FastAPI + uvicorn (async) | Required by plan; fits OpenAI-compatible API and OTel ecosystem. |
| Database | PostgreSQL 16 | Required by plan; relational integrity for tenants/policies/usage. |
| Cache / rate limits | Redis 7 | Required by plan; distributed counters and provider health state. |
| Observability | OpenTelemetry (traces + metrics), Prometheus, structured logs | Required by plan. NeMo IORails emits OTel metrics when `NEMO_GUARDRAILS_IORAILS_ENGINE=1`. |
| Packaging / runs | `uv` for dependency management, Docker for runtime | Locked, reproducible installs; portable deployment. |
| CI/CD | GitHub Actions | Required by plan. |
| Deployment (dev/demo) | Render free tier | Required by plan. Free-tier limits documented in `DEPLOYMENT.md`. |

### NeMo integration constraints discovered in Phase 0

- `nemoguardrails==0.25.0` depends on `fastembed>=0.2.2` and
  `onnxruntime>=1.17.0` as **hard** dependencies. These are large CPU
  dependencies and `fastembed` downloads ONNX embedding models on first use.
  This must be handled in Docker/CI (pre-download or accept cold-start cost).
- `sdd` (Presidio) extra is only available for `python_version < 3.13`.
  GLiNER-based PII detection is the current default path.
- Jailbreak heuristics: default thresholds are English-only and produce
  **31.19% detection / 7.44% false positives** on NeMo's dataset. These are
  starting points, not acceptance criteria. Do not present them as guarantees.
- NeMo's self-check rails require an LLM and depend on prompt-following
  quality. Purpose-built models are preferred for production input safety.

---

## 5. Security Rules (binding)

- API keys: store only a salted/peppered hash; never plaintext. Identify keys
  by a non-secret prefix, resolve by hash.
- Tenant isolation: every data access is tenant-scoped. Application-level
  filtering is necessary but not sufficient; assess PostgreSQL Row-Level
  Security.
- Fail closed for financial and security limits when Redis is unavailable and
  no safe cached enforcement is possible.
- No SSRF: never let request data control outbound URLs. Provider base URLs
  come from server-side configuration only.
- Input/output guardrails must be deterministic-testable and must not rely on
  the main model for enforcement.
- Logs/metrics/traces must not contain API keys, `Authorization` headers, or
  unredacted prompt/response content. Hash or truncate identifiers.
- Dependencies are pinned and scanned in CI (`pip-audit`, and a container scan).

---

## 6. Testing Rules

- Tests live under `tests/{unit,integration,security,evaluation,load}`.
- Tests must run without real provider keys. Use mocked HTTP (e.g. `pytest-httpx`,
  `aioresponses`, `respx`) and a fake clock where timing matters.
- Integration tests use testcontainers or a disposable local PostgreSQL/Redis;
  CI provides them as services. No shared external state.
- Security tests are mandatory before any production-readiness claim.
- Load tests record environment, concurrency, dataset, configuration, and
  limitations. Never fabricate results.
- Guardrail evaluation uses labelled datasets and reports precision, recall,
  false positives, false negatives, and compliance rate with confidence
  intervals where sample sizes are small.

---

## 7. Documentation Rules

- ADRs live in `docs/adr/` and use the template in
  `docs/adr/0000-template.md`.
- Every phase updates the relevant Phase 0 document if reality changes.
- API contracts live in `API_SPEC.md`; schema changes update it first.
- Runbooks and limitations live in `DEPLOYMENT.md`.

---

## 8. Repository Conventions

- Branch: work only on the assigned Arena branch. Commit incrementally with
  clear messages (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`).
- Do not commit generated artefacts, model weights, `.env`, or large datasets.
- Keep the modular-monolith boundaries; no new microservice without an ADR and
  explicit approval.
- Python style: `ruff` for lint/format, `mypy`/`ty` for typing, `pytest` for
  tests.
