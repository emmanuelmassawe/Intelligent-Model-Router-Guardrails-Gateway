# ADR-0004 — NeMo Guardrails In-Process Integration

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** HLD §4; LLD §1.5; SECURITY T03–T05/T15; EVALUATION §3
- **Evidence:** Phase 0 upstream research (see HLD §4): PyPI/GitHub docs for
  `nemoguardrails==0.25.0`, `NVIDIA-NeMo/Guardrails` (default branch
  `develop`, Apache-2.0).

## Context

Facts established in Phase 0:

- `nemoguardrails==0.25.0` requires Python `>=3.11,<3.14`; local Python 3.11.2
  is supported. Target Python 3.12 (support 3.11–3.13).
- `LLMRails` is **deprecated** in 0.25 (removal no earlier than 0.27); the
  `Guardrails` facade with the IORails engine is the supported path, and
  `await check_async(messages, rail_types=[INPUT|OUTPUT|TOOL_CALL|TOOL_RESULT])`
  runs rails **without** NeMo owning generation.
- `Guardrails(config, llm=<LLMModel>, require_iorails=True)` injects the
  application model; it must implement `generate_async`, `stream_async`,
  `model_name`/`provider_name`/`provider_url`. Main-backed rails (e.g.
  self-check) then call the gateway's routed model, keeping accounting in one
  place. Creating a new instance swaps models; `update_llm()` is not supported
  on IORails.
- Hard dependencies include `fastembed` and `onnxruntime` (heavy CPU deps;
  embedding models may download on first use). Pydantic v2 only.
- Jailbreak heuristic defaults (89.79 / 1845.65) are English-centric; upstream
  reports 31.19% detection / 7.44% false positives on its own dataset.
  Presidio (`sdd` extra) is unavailable on Python 3.13; GLiNER-PII (NIM) is the
  current PII path.
- NeMo's own FastAPI server exists (`/v1/chat/completions`,
  `/v1/check/messages`, `/v1/health`, …) but its docs frame the library server
  as PoC/dev-oriented; HA microservices are a paid NVIDIA platform offering.

## Decision

We will integrate NeMo Guardrails **as an in-process library**, pinned to
`nemoguardrails==0.25.0`, behind the gateway's own `NeMoGuardrailService`
adapter (LLD §1.5):

1. `Guardrails(RailsConfig, llm=<gateway LLMModel>, require_iorails=True)`,
   one cached instance per versioned config.
2. Deterministic validators run **first** and never depend on NeMo.
3. Input rails via `check_async(..., rail_types=[INPUT])` before routing;
   output rails via `check_async(..., rail_types=[OUTPUT])` after generation. `BLOCKED` ⇒ reject;
   `MODIFIED` ⇒ use modified content; NeMo exceptions ⇒ fail closed for that
   rail class.
4. The injected model is the gateway's routed provider adapter, so self-check
   calls are policy-checked, failover-capable, and accounted.
5. `NEMO_GUARDRAILS_IORAILS_ENGINE=1`; the gateway owns OTel
   `TracerProvider`/`MeterProvider` (NeMo emits metrics only when a provider
   is configured by the host app).
6. We will **not** use `LLMRails`, and will not let NeMo override tenant
   policy, budgets, or security limits.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. In-process SDK + injected model (selected)** | Infra $0; image-size cost from fastembed/onnxruntime | Medium (adapter + config mgmt) | Same trust boundary as gateway; deterministic layer independent | In-process failure contained by fail-closed mapping; version pinned | Low (one deployable) | Adapter isolates upstream API; sidecar possible later |
| B. NeMo server as sidecar service | Medium (extra service/hosting) | Medium–high | Second auth boundary; network hop with prompts | Independent scaling/failure; extra latency | Medium–high | Swap adapter implementation |
| C. Custom validators only | $0 | High to reach parity (rails catalog, jailbreak/PII models) | Full control; full burden of correctness | No upstream breakage | Medium | Add NeMo later behind same adapter |
| D. Let NeMo own generation (`rails.generate`) | Low | Low initially | Routing/accounting move outside gateway policy control | Tied to deprecated `LLMRails` direction | Low | Rewrite of provider path |

## Consequences

- (+) Routing, failover, and cost accounting stay in the gateway (plan mandate:
  NeMo must not silently change enforcement behaviour).
- (+) No extra service on a free-tier budget.
- (−) Image size / cold start from fastembed+onnxruntime (managed in
  DEPLOYMENT §4; currently unmeasured).
- (−) Upstream is Beta and API-moving: pin `0.25.0`, upgrade only via a
  compatibility review + full guardrail evaluation rerun (EVALUATION §3).
- (−) English-centric heuristic defaults require our own multilingual labelled
  datasets before any quality claim.

## Phase 3 Amendment (2027-01-01, verified against installed 0.25.0)

Implementation probing of the pinned package revised facts above:

- `Guardrails(config, llm=<custom>, require_iorails=True)` **raises**
  `ValueError`: IORails does not accept a custom LLM in 0.25. With an
  injected LLM the `Guardrails` facade therefore runs the **LLMRails
  engine** (the wrapper's supported fallback). Decision points 1/5/6 are
  amended: the adapter constructs
  `Guardrails(config, llm=<gateway LLMModel>, use_iorails=False)`
  explicitly — selecting the engine instead of relying on the
  warning-based silent fallback — and `NEMO_GUARDRAILS_IORAILS_ENGINE`
  is not set (it would only affect the managed-LLM path).
- The `Guardrails` facade, `check_async(messages, rail_types=[INPUT|OUTPUT])`,
  `RailsResult(status/content/rail)`, and async `shutdown()` were all
  verified against the installed package; contract tests live in
  `tests/unit/test_nemo_adapter.py` and `tests/security/`.
- Unchanged: in-process library, injected gateway model (NeMo never owns
  generation/credentials), deterministic-first ordering, fail-closed
  mapping on NeMo errors, input/output rails only in this phase.
- Revisit trigger moved forward: LLMRails removal (≥0.27) forces a choice
  between IORails managed-LLM mode (NeMo-owned judge endpoint/credentials)
  and the sidecar (Option B); an upgrade ADR + full re-evaluation is
  required before either.

## Verification

- Contract tests against the pinned version (config load, `check_async`
  input/output/tool rail types, injected-model interface, shutdown semantics).
- Labelled guardrail datasets per EVALUATION §2–3 before enforcement claims.
- CI fails on unpinned `nemoguardrails` changes.

## Future Triggers

- NeMo 0.26/0.27 changes (esp. `LLMRails` removal) ⇒ upgrade ADR + re-evaluation.
- Isolation/compliance requirement ⇒ reconsider sidecar (Option B).
- Measured image/cold-start unacceptable on target host ⇒ revisit extras
  (e.g. drop `jailbreak`/`sdd` extras, pre-baked embedding models).
