# PRD — Intelligent Model Router & Guardrails Gateway

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Owner:** Emmanuel Massawe
**Status:** Draft for human approval

---

## 1. Problem Statement

Organizations consuming multiple LLM providers today integrate each provider
separately. This creates:

- Provider-specific request/response formats and SDKs.
- Uncontrolled spending and no centralized token visibility.
- Repeated, inconsistent security controls in every client application.
- Exposure to prompt injection, jailbreaks, and sensitive-data leakage.
- No central place to enforce tenant restrictions or model access.
- No graceful handling of provider outages and rate limits.
- Vendor lock-in at the application layer.

The gateway is a **provider-independent AI infrastructure layer** that sits
between client applications and LLM providers. Clients make one API call; the
gateway authenticates, enforces tenant policy, applies guardrails, routes to a
provider/model, validates the response, accounts for usage and cost, and
returns a normalized response.

---

## 2. Goals

1. One OpenAI-compatible API for multiple providers.
2. Centralized authentication, authorization, and tenant isolation.
3. Enforceable tenant policies before any model call is made.
4. Defense-in-depth input and output guardrails (deterministic + NeMo).
5. Explainable, policy-compliant hybrid routing.
6. Accurate usage and **estimated** cost accounting.
7. Resilience: bounded retries, circuit breakers, failover, timeouts.
8. Distributed rate limiting and quotas.
9. Observability: metrics, traces, structured logs, audit events.
10. A measurable evaluation and benchmarking story.

## 3. Non-Goals (initial scope)

- Not an LLM chatbot or end-user product.
- Not a model training/fine-tuning platform.
- Not a vector database or RAG platform (RAG is a future integration).
- Not a provider billing system; costs are **estimates**, never invoices.
- No streaming in the first implementation (designed, then implemented after
  security/accounting implications are settled).
- No real provider API keys or paid inference during development without
  approval.

---

## 4. Personas

| Persona | Need |
|---|---|
| Application developer | One API, one key, predictable errors, OpenAI-like shapes. |
| Platform/ops engineer | Health, readiness, metrics, logs, deployment, no pager storms. |
| Security engineer | Policy enforcement, guardrails, audit trail, no data leakage. |
| Finance/tenant admin | Usage, estimated cost, quotas, budgets. |
| AI/eval engineer | Routing quality, guardrail detection quality, reproducibility. |

---

## 5. Functional Requirements

### FR-01 Unified API
Provider-independent endpoints (initial):
`POST /v1/chat/completions`, `GET /v1/models`, `GET /v1/usage`,
`GET /health`, `GET /ready`, `GET /metrics`.
OpenAI-compatible request/response where practical; document limitations.

### FR-02 Authentication & Tenancy
- API key authentication with secure hashing.
- Tenant identification from the key.
- Key revocation, permissions/scopes, and expiry.
- Authentication audit events.
- No plaintext key storage.

### FR-03 Tenant Policy Engine
Tenant-level configuration: allowed providers/models, max request size, max
context tokens, monthly spending limit, request rate limit, token budget, data
privacy restrictions, model access permissions.
**All policy checks happen before model execution.**

### FR-04 Input Guardrails
- Deterministic validation (size, schema, encoding, language allowlist).
- NeMo Guardrails flows: self-check input, jailbreak heuristics/model, PII
  detect/mask, content safety, topic control as configured.
- Prompt-injection signals via NeMo plus deterministic heuristics.
- Guardrail decisions recorded with no unnecessary raw prompt storage.

### FR-05 Intelligent Model Router
Hybrid, two-layer routing:
- **Layer A (deterministic policy):** provider/model allowlists, budgets,
  context limits, required capabilities, tenant restrictions, provider
  availability, rate limits. Mandatory; cannot be overridden.
- **Layer B (classification):** task category, complexity, required
  capabilities, latency/cost preferences. Starts rules-based; an LLM-based
  classifier may be added only after the rules baseline is measured.
- Structured routing decision: provider, model, category, strategy, policy
  result, reason, fallback candidates, estimated cost.

### FR-06 Provider Abstraction
Adapters for OpenAI, Google Gemini, Anthropic, and custom OpenAI-compatible
endpoints. Capability validation and normalized provider errors.
Parameter support differences are explicit.

### FR-07 Provider Failover & Reliability
Configurable bounded retries, exponential backoff with jitter, timeout
handling, provider health tracking, circuit breaker, fallback model selection.
Never retry indefinitely. Never silently change to a model that violates
requested capabilities or tenant policy.

### FR-08 Usage & Cost Tracking
Record tenant, API key, provider, model, input/output/total tokens, latency,
estimated cost, status, failure reason, timestamp.
Pricing is configurable and versioned. Costs are labelled estimates.

### FR-09 Rate Limiting & Quotas
Per-tenant and per-key request rate limits, request quotas, token budgets,
monthly spending limits. Redis-backed distributed counters.
Defined fail-closed/fail-open behaviour per limit class (see `SECURITY.md`).

### FR-10 Output Guardrails
Validate responses before returning: sensitive data leakage, disallowed
content, response/format validation, structured-output validation, max length.
Record decisions without storing unnecessary sensitive content.

---

## 6. Non-Functional Requirements

Initial targets below are **proposals**, not contractual SLOs. Each must be
justified, measured, and approved before being treated as a requirement.

| Category | Initial proposal | Notes |
|---|---|---|
| Availability | Single-instance dev target; no HA claim on free tier | Free-tier sleep/restart documented in `DEPLOYMENT.md`. |
| Latency overhead | Gateway-added p95 < 150 ms excluding provider inference | Measured locally; provider latency tracked separately. |
| Routing correctness | 100% policy compliance (no policy violation) | Safety property; measured by policy test suite. |
| Guardrail detection | NeMo baseline thresholds are starting points only | Must be evaluated on our labelled dataset. |
| Durability | Usage/audit writes acknowledged before response when possible | At-least-once accounting with idempotency keys. |
| Scalability | Stateless gateway; shared Redis/PostgreSQL | Horizontal scaling of API instances. |
| Security | No plaintext secrets; tenant isolation tested | See `SECURITY.md`. |

**Do not invent SLOs.** Finalize targets only after baseline measurements in
Phase 7.

---

## 7. Constraints

- Python 3.11–3.13 (NeMo 0.25.0 constraint).
- No Docker daemon in the Phase 0 sandbox; Docker is used in CI/deployment.
- Outbound network in the sandbox is restricted to package registries and
  GitHub; provider API calls and model downloads are mocked until real
  credentials are approved.
- `fastembed`/`onnxruntime` are hard NeMo dependencies; image size and
  cold-start must be managed.
- Free-tier hosting has sleep, retention, and capacity limits.

---

## 8. Assumptions

1. A PostgreSQL and Redis instance are available for development (local or CI
   services).
2. Provider credentials are supplied at runtime via environment/secret
   configuration, never committed.
3. NeMo Guardrails is used as a library, not as a separate microservice, in the
   initial architecture.
4. Tenants and keys are provisioned through an admin path (Phase 2+) or seed
   scripts; there is no public signup in the initial scope.
5. The gateway is a synchronous request path initially; streaming is deferred.

---

## 9. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| NeMo 0.25 is Beta and API-moving (`LLMRails` deprecated) | Integration breakage on upgrade | Pin version; isolate NeMo behind an adapter; ADR. |
| NeMo heavy deps (fastembed/onnxruntime) | Large image, cold start, CI time | Pre-build image; document limits; lazy model load. |
| Guardrail false positives/negatives | Bad UX / safety gaps | Labelled dataset, threshold tuning, deterministic layer. |
| Free-tier Redis/DB limits | Unreliable dev environment | Abstract backends; fail-closed policy; document. |
| Provider API drift | Adapter breakage | Contract tests with mocked HTTP; versioned adapters. |
| Cost estimate inaccuracy | Misleading finance data | Versioned pricing; label as estimates; reconcile later. |
| Scope creep into streaming/RAG | Delays | Explicit non-goals; phase gates. |

---

## 10. Success Criteria (qualitative, measurable later)

- An authenticated client can request a completion through one API and receive a
  normalized response from at least one provider.
- A tenant policy violation is rejected **before** any provider call.
- A guardrail violation is rejected or modified with an auditable decision.
- A provider outage triggers a bounded failover or a clear normalized error.
- Usage and estimated cost are queryable per tenant/key/model.
- Routing decisions are explainable and reproducible for a given input.
- Security tests cover the threat model in `SECURITY.md`.
- No fabricated benchmark results anywhere in the repository.

---

## 11. Approval Request

Phase 0 asks the human owner to approve:
1. The problem framing and scope.
2. The NeMo integration approach (in-process SDK, `Guardrails`/`IORails`).
3. The proposed initial NFR targets as **non-contractual** starting points.
4. The phase plan and gates in `PHASE_PLAN.md`.
5. The ADR set and trade-offs.

Approval is required before Phase 1 (Project Foundation) begins.
