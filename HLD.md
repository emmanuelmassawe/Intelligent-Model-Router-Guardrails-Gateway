# HLD — High-Level Architecture

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01

---

## 1. System Context

The gateway is a provider-independent AI infrastructure layer. Clients hold a
gateway API key. The gateway holds provider credentials and tenant policies.
Provider APIs are called only by the gateway.

```mermaid
flowchart LR
    Client["Client application"]
    GW["Intelligent Model Router & Guardrails Gateway"]
    OpenAI["OpenAI"]
    Gemini["Google Gemini"]
    Anthropic["Anthropic"]
    Custom["Custom OpenAI-compatible endpoint"]
    NeMo["NeMo Guardrails (in-process)"]
    PG[("PostgreSQL")]
    Redis[("Redis")]
    Obs["Prometheus / Grafana / OTel"]

    Client -->|"HTTPS + gateway API key"| GW
    GW --> NeMo
    GW --> OpenAI
    GW --> Gemini
    GW --> Anthropic
    GW --> Custom
    GW --> PG
    GW --> Redis
    GW --> Obs
```

---

## 2. Request Lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI Gateway
    participant AUTH as Auth + Tenant
    participant POL as Policy Engine
    participant ING as Input Guardrails
    participant RT as Hybrid Router
    participant PR as Provider Adapter
    participant OG as Output Guardrails
    participant AC as Usage Accounting

    C->>API: POST /v1/chat/completions (API key)
    API->>AUTH: authenticate key, resolve tenant
    AUTH-->>API: tenant + permissions
    API->>POL: evaluate tenant policy (provider/model/budget/limits)
    POL-->>API: allow / deny (before any model call)
    API->>ING: deterministic validation + NeMo input rails
    ING-->>API: PASSED / MODIFIED / BLOCKED
    alt blocked
        API-->>C: 4xx guardrail rejection (no provider call)
    end
    API->>RT: classify + select provider/model (Layer A then Layer B)
    RT-->>API: routing decision (provider, model, fallbacks, reason, est. cost)
    API->>PR: generate (timeout, retry, circuit breaker)
    PR-->>API: raw completion + usage
    API->>OG: output rails + response validation
    OG-->>API: PASSED / MODIFIED / BLOCKED
    API->>AC: record usage, latency, estimated cost, audit event
    API-->>C: normalized response
```

Key invariant: **no provider call occurs before authentication, tenant policy,
and input guardrails complete.**

---

## 3. Module Overview

Modular monolith, one deployable FastAPI process. Internal boundaries are
enforced by tests/import-linter.

| Module | Responsibility |
|---|---|
| `app/api/v1` | HTTP routes, request/response schemas, error mapping. |
| `app/core` | Config, exceptions, logging, security primitives. |
| `app/auth` | API key hashing/verification, tenant resolution, dependencies. |
| `app/tenants` | Tenant model, repository, service. |
| `app/policies` | Tenant policy schema, evaluation engine, repository. |
| `app/guardrails` | Input/output pipeline, deterministic validators, NeMo adapter. |
| `app/routing` | Layer A policy routing, Layer B classifier, decision object. |
| `app/providers` | Provider registry, adapters (OpenAI, Gemini, Anthropic, custom). |
| `app/reliability` | Retry, circuit breaker, failover, timeout. |
| `app/usage` | Token tracking, cost calculator, accounting writer. |
| `app/rate_limiting` | Redis counters, quotas, spend limits, fail-closed policy. |
| `app/observability` | Metrics, tracing, audit logging. |
| `app/database` | Models, repositories, session/transaction management. |

Full interface-level detail is in `LLD.md`.

---

## 4. NeMo Guardrails Integration

**Decision:** use NeMo as an **in-process library**, not a separate service.
See `docs/adr/0004-nemo-integration.md`.

```mermaid
flowchart LR
    GW["Gateway guardrail pipeline"]
    NEMO["nemoguardrails 0.25.0"]
    CFG["RailsConfig (config.yml + Colang)"]
    CHK["check_async(input/output)"]
    LLM["Injected LLMModel adapter"]
    PROV["Gateway provider registry"]

    GW --> NEMO
    CFG --> NEMO
    NEMO --> CHK
    CHK --> LLM
    LLM --> PROV
```

- `Guardrails(config, llm=<gateway LLMModel>, require_iorails=True)`.
- Input rails run before routing/generation; output rails after generation.
- Self-check input/output and other main-backed rails call the **injected
  gateway model**, so those calls are routed/accounted like any other.
- Deterministic validators (length, schema, encoding, allowlists) run before
  NeMo and do not depend on it.
- NeMo is pinned to `0.25.0`; `LLMRails` is deprecated and will not be used.
- Heavy NeMo deps (`fastembed`, `onnxruntime`) are accepted; image size and
  cold start are managed in `DEPLOYMENT.md`.

**Why not the NeMo FastAPI server:** it would add a second service, a second
auth boundary, and a network hop, while duplicating routing we must own. It
remains a documented fallback if in-process isolation becomes insufficient.

---

## 5. Data Stores

### PostgreSQL (system of record)
- `tenants`
- `api_keys` (hashed, prefix-indexed; no plaintext)
- `tenant_policies`
- `provider_configs` (credentials reference only, never secrets in DB)
- `model_configs` (capabilities, pricing version)
- `usage_records`
- `audit_events`

Tenant-scoped queries everywhere; evaluate PostgreSQL Row-Level Security for
defense in depth. See `LLD.md` for DDL.

### Redis (ephemeral/shared state)
- Rate-limit counters and quotas (sliding window / token bucket).
- Provider health and circuit-breaker state.
- Short-lived request state and idempotency keys.
- Safe caches only (model catalog, pricing).

Redis loss must not silently disable financial controls: see the fail-closed
policy in `SECURITY.md` and `LLD.md`.

---

## 6. Provider Abstraction

```mermaid
classDiagram
    class ProviderAdapter {
        <<abstract>>
        +capabilities() CapabilitySet
        +generate(request) ProviderResponse
        +generate_stream(request) Stream
        +normalize_error(exc) GatewayError
    }
    class OpenAIAdapter
    class GeminiAdapter
    class AnthropicAdapter
    class CustomOpenAIAdapter
    class ProviderRegistry {
        +resolve(name, capabilities) ProviderAdapter
        +health(name) HealthState
    }
    ProviderRegistry o--> ProviderAdapter
```

- Adapters expose **capabilities** (chat, tools, vision, structured output,
  context window, streaming) so routing can match requirements.
- Provider-specific parameters are validated and rejected explicitly if
  unsupported; no silent coercion.
- Errors are normalized to the gateway error model (see `API_SPEC.md`).
- Custom OpenAI-compatible endpoints use the same adapter shape with
  server-configured base URLs (SSRF-safe: no client-supplied URLs).

---

## 7. Hybrid Router

Two layers, strictly ordered:

**Layer A — Deterministic policy routing (mandatory):**
1. Tenant allowed providers/models.
2. Required capabilities vs. model capability registry.
3. Context window vs. request token estimate.
4. Spend/token budget and rate limits.
5. Provider availability (health + circuit breaker).
6. Data-privacy restrictions (e.g. region/provider class).

**Layer B — Classification (advisory, cannot override Layer A):**
- Rules-based classifier first: keywords, message shape, requested format,
  explicit hints (`response_format`, `tools`, `temperature`, message length).
- Produces: category, complexity, latency/cost preference, required
  capabilities.
- An LLM-based classifier is allowed only after the rules baseline is measured
  and only as an additional signal.

Output: `RoutingDecision(provider, model, category, strategy, policy_result,
reason, fallbacks, estimated_cost)`. Every decision is persisted for
evaluation.

---

## 8. Reliability

- **Timeout:** per-provider connect/read/total timeouts, configurable.
- **Retry:** bounded attempts, exponential backoff with jitter, retry only
  idempotent/safe failures (network, 429, 5xx; not 4xx validation).
- **Circuit breaker:** per provider; open/half-open/closed; failure threshold
  and reset timeout configurable.
- **Failover:** ordered fallback candidates from the routing decision; each
  candidate must satisfy Layer A constraints.
- **Graceful degradation:** if all providers fail, return a normalized error;
  if guardrails are unavailable, deterministic layer still enforces policy
  and the request fails closed for the affected class.

---

## 9. Observability

- Structured JSON logs with request/trace IDs; no secrets or raw prompts.
- OpenTelemetry traces across gateway and provider calls.
- Prometheus metrics (gateway + NeMo IORails metrics when enabled).
- Audit events for auth, policy decisions, guardrail blocks, and admin changes.
- Metrics families: gateway request/latency/errors, routing decisions/fallbacks,
  guardrail rejections/latency, provider latency/errors/retries/circuit state,
  usage tokens/estimated cost.

---

## 10. Deployment Topology

Initial: one Docker image, one FastAPI process (uvicorn), PostgreSQL, Redis.

```mermaid
flowchart LR
    LB["Render / platform proxy"] --> API["FastAPI (uvicorn)"]
    API --> PG[("PostgreSQL")]
    API --> Redis[("Redis")]
    API --> Providers["LLM providers (HTTPS)"]
```

Free-tier limits (sleep, DB retention, Redis capacity) are documented in
`DEPLOYMENT.md`. Production upgrades are documented, not assumed.

---

## 11. Architecture Alternatives & Trade-offs

| Decision | Selected | Alternatives | Why |
|---|---|---|---|
| Application shape | Modular monolith | Microservices, serverless functions | Plan mandates no unnecessary microservices; one deployable simplifies auth, accounting, and consistency. |
| Guardrails | In-process NeMo SDK | NeMo server sidecar; pure custom validators | Owning routing/accounting requires generation in-process; sidecar adds a service and auth boundary. Custom-only loses NeMo's rails catalog. |
| LLM framework access | Application-owned `LLMModel` injection | Let NeMo own generation (`rails.generate`) | Injection keeps routing, failover, and cost accounting in the gateway. |
| Classification | Rules-first, LLM optional | LLM-first classifier | Cheaper, deterministic, reproducible; measure before adding an LLM call. |
| Database | PostgreSQL | SQLite (dev), NoSQL | Relational integrity and RLS for tenants; plan mandate. |
| Rate limiting | Redis | DB counters, in-process | Distributed, atomic, fast; plan mandate. Fail-closed policy required. |
| Streaming | Deferred | Implement now | Requires cancellation, accounting, and output-validation design first. |
| Sync vs async | Async FastAPI | Sync workers | Provider I/O bound; async gives concurrency with bounded pools. |

Additional ADRs live in `docs/adr/`.

---

## 12. Open Questions for Approval

1. Is the in-process NeMo integration acceptable, or is a sidecar required for
   isolation/compliance reasons?
2. Do the proposed non-contractual NFR targets match expectations?
3. Are the initial providers (OpenAI, Gemini, Anthropic, custom
   OpenAI-compatible) the correct first set?
4. Is deferred streaming acceptable for the first milestone?
5. Which tenant provisioning path is expected first (seed script vs admin API)?
6. What data-residency/privacy constraints apply to tenant data?

Answers to these refine `LLD.md`, `SECURITY.md`, and `PHASE_PLAN.md`.
