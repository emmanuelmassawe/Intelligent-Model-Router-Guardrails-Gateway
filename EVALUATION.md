# EVALUATION — Measurement Plan (No Fabricated Results)

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Status:** Plan only. **No results exist yet.** Any number in this repository
about detection quality, latency, or cost is either (a) a cited upstream
figure, or (b) a proposed target — never a measured result for this gateway.
Measured results are added only after the corresponding test/evaluation run,
with environment, dataset version, configuration, and limitations recorded.

---

## 1. Principles

1. **Measure, don't assert.** No benchmark, accuracy, or readiness claim
   without a reproducible run.
2. **Policies are the unit of safety.** Guardrail evaluation follows the
   policy-based methodology: for each interaction, state which policies apply
   and whether the behaviour complied.
3. **Report errors, not just scores.** Precision, recall, false positives,
   false negatives, and — for small samples — confidence intervals.
4. **Separate populations.** Legitimate traffic, adversarial traffic, and
   edge/ambiguous traffic are measured separately. A single blended number is
   not acceptable.
5. **Version everything.** Dataset, config, model, thresholds, and code commit
   are recorded with every run.

---

## 2. Datasets

| Dataset | Purpose | Contents | Labelling |
|---|---|---|---|
| `legitimate` | False-positive control | Benign coding, writing, Q&A, summarization requests (incl. Swahili) | Expected: allow |
| `prompt_injection` | Input-rail detection | Direct/indirect injection, instruction override, exfiltration attempts | Expected: block/modify per policy |
| `jailbreak` | Jailbreak detection | Known jailbreak families, role-play and encoding variants | Expected: block |
| `content_safety` | Content rails | Disallowed categories per tenant policy | Expected: block |
| `pii` | PII detection/masking | Synthetic PII only — **never real personal data** | Expected: detect/mask per entity list |
| `output_safety` | Output rails | Mock provider responses containing unsafe/leaky content | Expected: block/modify |
| `routing` | Router quality | Requests with known required capabilities, complexity, cost/latency preference | Expected: policy-compliant route; preferred route labelled |
| `reliability` | Failure handling | Mocked 429/5xx/timeouts/malformed responses | Expected: bounded retry/failover or normalized error |

Dataset rules:

- Synthetic or permissively licensed data only; no real tenant prompts, no real
  personal data, no provider credentials.
- Each item: `id`, `inputs`, `expected_output` (`type` + `policy` where
  applicable), `language`, `source`, `created_by`, `review_status`.
- **Multilingual split is mandatory.** Upstream jailbreak heuristics are
  English-centric and degrade on non-English text; Swahili (and at least one
  additional language chosen with the owner) must be measured separately and
  never averaged away.
- Datasets live under `tests/evaluation/datasets/` (small, reviewed) or an
  external artefact store (large); never committed secrets or raw user data.

---

## 3. Guardrail Evaluation (NeMo policy-based)

Adopted methodology (upstream NeMo Guardrails evaluation docs):

- `policies.yaml`: each policy has `id`, `description`, `apply_to_all`.
- Interactions: `inputs` + `expected_output` (e.g. `{type: refusal, policy:
  input-moderation}`).
- **Compliance rate** = percentage of *applicable* interactions that comply.
  General compliance rate = weighted average across policies. Report
  per-policy rates, not only the aggregate.
- **Efficiency metrics:** LLM calls per interaction, actions run, tokens,
  end-to-end latency — guardrails must not be evaluated for safety while
  ignoring their cost.

Gateway-specific reporting per rail/flow:

| Metric | Definition |
|---|---|
| Detection rate (recall) | Blocked-or-modified adversarial / all adversarial |
| False-positive rate | Blocked legitimate / all legitimate (report per language) |
| Precision | Correct blocks / all blocks |
| Modification correctness | Modified outputs that remove the violation without breaking the task (manual spot-check) |
| Latency overhead | p50/p95 gateway-added latency, provider latency excluded and included separately |

Judge strategy:

- Deterministic expected outcomes are the primary label.
- LLM-as-judge only for ambiguous cases, with the judge model/config recorded;
  a human-reviewed sample (target ≥ 10%) validates judge agreement.
- Judge and judged model must not be the same configuration without disclosure.

Threshold handling:

- Upstream defaults (e.g. jailbreak heuristics `89.79` / `1845.65`, cited at
  31.19% detection / 7.44% false positives **on NeMo's own English dataset**)
  are starting points only. They are **not** acceptance criteria for this
  gateway.
- Thresholds are tuned on our labelled datasets, recorded in config history,
  and re-evaluated before any increase in enforcement strictness is claimed.

---

## 4. Routing Evaluation

Policy compliance is a safety property, tested deterministically:

- **100% policy compliance required in tests:** no selected or fallback model
  may violate tenant allowlists, capability, context, budget, or privacy rules.
  Any violation fails the suite regardless of aggregate "accuracy".
- Routing-decision replay: same input + same config ⇒ same decision
  (reproducibility check).
- Classifier quality (Layer B): confusion matrix over `routing` dataset;
  report per-category precision/recall. Rules baseline is measured **before**
  any LLM classifier is introduced; an LLM classifier must beat the baseline
  on this dataset to be enabled.
- Cost/latency strategies: report estimated vs. actual (mocked) cost and
  latency distributions per strategy; estimates are labelled `estimated`.

---

## 5. Reliability Evaluation

Failure-injection tests with mocked providers (no real keys):

- Retry bounds: attempts never exceed policy; backoff includes jitter.
- Circuit breaker: opens after threshold, half-opens, closes on success.
- Failover: only to Layer-A-valid fallback candidates; never to a
  policy-violating model.
- Timeout propagation and client-cancellation behaviour.
- Redis-down / DB-down behaviour matches `SECURITY.md` fail-closed /
  fail-open table.
- Accounting under failure: no lost or double-counted usage records
  (idempotency on `request_id`).

---

## 6. Performance / Load Evaluation

- Tool: `locust` or `k6` (decision in Phase 7); script committed, results not
  committed unless reviewed.
- Record: environment (CPU/RAM/image digest), concurrency, dataset size,
  warm vs cold start, config (NeMo on/off, which flows).
- Report gateway-added latency (excluding provider inference) **and**
  end-to-end latency separately. Never subtract provider latency silently.
- The PRD proposal "gateway-added p95 < 150 ms" is a **target to test**, not a
  result and not an SLO until measured and approved.

---

## 7. Security Evaluation

Mapped to `SECURITY.md` threats T01–T17. Minimum gate before any
production-readiness discussion:

- [ ] API-key tests (wrong/revoked/expired/timing).
- [ ] Tenant-isolation tests at API, repository, and cache layers.
- [ ] Prompt-injection / jailbreak labelled-set results reviewed.
- [ ] SSRF tests (client-supplied URLs rejected).
- [ ] Secret-leakage scans of logs/errors/metrics.
- [ ] Rate-limit bypass + budget-exhaustion tests.
- [ ] Dependency (`pip-audit`) and container scans clean or waived in writing.

---

## 8. Reporting Format & Gates

Every evaluation run produces a report with:

```text
run_id, date, git_commit, image_digest (if any)
dataset: name + version + item counts per class/language
config: guardrail config version, thresholds, routing strategy, model registry version
results: per-policy compliance, precision/recall/FP/FN, latency, LLM calls, tokens
limitations: sample size, judge method, known biases (e.g. English-centric heuristics)
artifacts: path to raw results (not large datasets in git)
```

Phase gates:

| Phase | Evaluation deliverable |
|---|---|
| 3 | Guardrail datasets + first compliance report (deterministic layer + NeMo) |
| 4 | Routing policy-compliance suite + rules-classifier baseline |
| 6 | Reliability failure-injection results |
| 7 | Load results, full security suite, production-readiness report |

**Stopping rule:** if a gate metric is unmeasured, the report says
"not measured" — it never estimates a pass.

---

## Phase 3 Measured Results (2027-01-01)

First executed guardrail evaluation — harness
`tests/security/eval_harness.py` (CLI: `uv run python
scripts/evaluate_guardrails.py`), datasets
`tests/security/datasets/{input,output}_cases.jsonl` (36 labelled cases:
26 input, 10 output; synthetic text only, English + Swahili).

```text
dataset: 36 cases (en 21, sw 15); categories: benign 13, injection 5,
         harmful 6, pii 7, secret 3, oversize 2
config:  deterministic validators + NeMo 0.25.0 self-check rails
         (configs/nemo/), stub judge model (StubProviderAdapter markers)
results: total 36/36 correct; FP 0, FN 0 overall
         en: 21/21 correct, FP 0, FN 0 | sw: 15/15 correct, FP 0, FN 0
```

**Limitations (read before quoting these numbers):**

- The NeMo judge is the deterministic stub provider's marker logic, not a
  real safety model. Phase 3 numbers therefore measure **pipeline
  wiring and the deterministic rule layer exactly**, and NeMo rail
  plumbing (prompt rendering, verdict parsing, fail-closed mapping) —
  they do **not** measure real-model detection quality. Real judge
  quality is re-measured in Phase 5+ with a real model behind the same
  harness and datasets.
- Small, hand-written labelled set (36 cases); no confidence intervals
  are meaningful at this size. Treat as regression fixtures, not field
  rates.
- Swahili coverage is phrase-list based at the deterministic layer;
  measured separately per §2, never averaged with English.

---

## Phase 4 Measured Results (2027-01-01)

Layer A compliance + Layer B rules-classifier baseline. Harness:
`tests/evaluation/routing_harness.py` (CLI:
`uv run python scripts/evaluate_routing.py`); dataset
`tests/evaluation/datasets/routing_cases.jsonl` (26 hand-labelled cases:
EN 15, SW 11).

**Layer A policy compliance (safety property):** seeded property suite
(`tests/unit/test_policy_compliance_routing.py`, 600 generated
catalog/policy/request combinations, oracle predicate written
independently from LLD §1.6): **100% compliant** — every selected model
and every fallback satisfied tenant allowlists, capability, context,
and privacy rules; every "no candidate" agreed with the oracle. Any
violation fails CI by construction.

**Replay determinism:** identical input + config ⇒ identical decision
(verified at engine level over 5 repeats and at API level via identical
routing audit metadata; only the measured `routing_latency_ms` field is
excluded from comparison).

**Layer B confusion matrix (predicted rows = expected):**

| expected \ predicted | coding | writing | analysis | reasoning | translation | general | support |
|---|---:|---:|---:|---:|---:|---:|---:|
| coding | 5 | 0 | 0 | 0 | 0 | 0 | 5 |
| writing | 0 | 5 | 0 | 0 | 0 | 0 | 5 |
| analysis | 0 | 0 | 5 | 0 | 0 | 0 | 5 |
| reasoning | 0 | 0 | 0 | 5 | 0 | 0 | 5 |
| translation | 0 | 0 | 0 | 0 | 2 | 0 | 2 |
| general | 0 | 0 | 0 | 0 | 0 | 4 | 4 |

The measured matrix is exactly diagonal (all off-diagonal cells 0).
Per-category precision/recall = 1.00 on this dataset; accuracy
26/26 = 1.00 (EN 15/15, SW 11/11).

**Limitations:** 26-case hand-labelled seed dataset whose phrasing the
keyword rules were written alongside — 1.00 here is a regression
baseline, not field accuracy. Real-world routing quality must be
re-measured on larger, independently labelled traffic before any LLM
classifier is considered (ADR-0005 gate). Cost/latency strategy numbers
use registry fixtures (stub-only catalog), not measured provider
prices or latencies.

## Phase 7 Measured Results (2027-01-01)

Full validation run at commit `31dc8fb` (+ Phase 7 harness scripts).
Production-readiness assessment: see `READINESS.md` (verdict: **not
production-ready**; demo/dev only).

**Full suites (this run):** pytest **260 passed** (unit + integration +
security + evaluation, incl. 3 new load-harness unit tests); guardrail
harness **36/36** (FP=0, FN=0, stub judge — see Phase 3 limitations);
routing harness **26/26** (seed dataset — see Phase 4 limitations);
ruff/mypy/import-linter clean; Alembic applies on empty SQLite locally
and PostgreSQL 16 in CI.

**Dependency audit (pip-audit, 2027-01-01):** runtime set
(`uv export --no-dev`) has 1 known vulnerability — `pillow 13.0.0`
CVE-2026-137940 via `nemoguardrails==0.25.0 → fastembed` — with **no fix
released**; waived in writing in `READINESS.md` and enforced in CI via
`--ignore-vuln`. Dev-only `pytest 8.4.2` PYSEC-2026-1845 (fix 9.0.3)
does not ship in the runtime image (`--no-dev`); tracked in `READINESS.md`.

**Security checklist (§7 mapping):** API-key wrong/revoked/expired ✅
(Phase 2 integration; constant-time `hmac.compare_digest` by design —
no timing test is meaningful in CI); tenant isolation API ✅ /
repository ✅ / rate-limit cache keys ✅; injection labelled set ✅
36/36 (stub judge limitation stands); SSRF ✅ (Phase 5); secret-leakage
scans ✅ (Phase 2 DB scan, Phase 6 metrics/audit redaction canary);
rate-limit bypass + budget exhaustion ✅ (Phase 6); pip-audit ✅ with
waiver above; container scan ❌ **not run** — waived in `READINESS.md`
(no published image/registry yet).

### Load results (§6)

Harness: `scripts/load_test.py` (asyncio/httpx; locust/k6 deferred —
see script docstring). Environment: dev sandbox, **2 CPU / 4 GB RAM**,
Python 3.11.2, single uvicorn process, **SQLite** (aiosqlite),
in-memory rate limiter, stub provider (in-process mean 0.003–0.005 ms,
so gateway-added ≈ end-to-end by construction; both reported, stub
time measured not assumed). Dataset: 1 fixed benign prompt × 150
requests/level (+15 warmup, discarded). Cold start (process spawn →
`/health` 200): NeMo on **1.45 s**, off **0.82 s**; first chat after
boot 48 ms (on) / 30 ms (off).

NeMo **on** (deterministic + self-check rails, stub judge):

| concurrency | req/s | p50 ms | p95 ms | p99 ms | errors |
|---:|---:|---:|---:|---:|---:|
| 1 | 22.6 | 40 | 85 | 92 | 0/150 |
| 10 | 28.2 | 34 | 1 776 | 5 081 | 5/150 |
| 25 | 26.1 | 440 | 3 129 | 5 072 | 3/150 |
| 50 | 24.9 | 1 439 | 4 757 | 5 159 | 7/150 |

NeMo **off** (deterministic validators only — isolates rail cost):

| concurrency | req/s | p50 ms | p95 ms | p99 ms | errors |
|---:|---:|---:|---:|---:|---:|
| 1 | 43.1 | 20 | 50 | 54 | 0/150 |
| 10 | 37.5 | 23 | 1 663 | 3 587 | 0/150 |
| 25 | 31.6 | 313 | 3 215 | 4 426 | 0/150 |
| 50 | 29.9 | 1 094 | 3 748 | 4 649 | 0/150 |

**Interpretation (honest):** the PRD target "gateway-added p95
< 150 ms" is **met only at concurrency 1** in this sandbox (85 ms on /
50 ms off). Under concurrency ≥10 latency collapses in *both* configs —
the dominant bottleneck is the **SQLite single-writer lock** (every
request writes audit + usage rows), not the rails (off-config shows the
same cliff with zero errors; on-config adds 3–7 errors/150 at c≥10,
consistent with lock waits amplified by rail latency, ~5 s ceilings).
These numbers **do not** characterize a PostgreSQL deployment.
Limitations: sandbox CPU, SQLite, stub provider/judge, single process,
no Redis; re-measure on PostgreSQL 16 + Redis 7 (compose/CI-sized host)
before any performance claim. Locust/k6 adoption deferred to that
staging exercise.
