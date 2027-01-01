# LLD — Low-Level Design

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Companion:** `HLD.md`, `API_SPEC.md`, `SECURITY.md`, `EVALUATION.md`

This document defines interfaces and algorithms before implementation. It is a
design contract, not code.

---

## 1. Module Responsibilities & Key Interfaces

### 1.1 `app/core`

- `config.py` — typed settings via `pydantic-settings`; no secret values in
  code; environment-only secrets.
- `exceptions.py` — domain exceptions:
  `AuthenticationError`, `TenantPolicyError`, `GuardrailBlockedError`,
  `ProviderError`, `ProviderUnavailableError`, `RateLimitExceeded`,
  `BudgetExceeded`, `ValidationError`, `TimeoutError`.
- `logging.py` — JSON structured logs, redaction filters, request/trace IDs.
- `security.py` — API key generation, hashing, constant-time verification,
  secure random, timing-safe compare.

API key scheme:
```python
def generate_api_key() -> tuple[str, str]:
    """Return (plaintext_key, key_prefix). Plaintext shown once."""
    raw = "gwg_" + secrets.token_urlsafe(32)
    prefix = raw[:12]
    return raw, prefix

def hash_api_key(raw: str) -> str:
    """HMAC-SHA256 with server-side pepper; constant-time verify."""
    return hmac.new(PEPPER, raw.encode(), hashlib.sha256).hexdigest()
```
- Store `prefix` (lookup) + `hash` (verify). Never store plaintext.
- Pepper comes from environment; rotation requires a rehash/reissue runbook.

### 1.2 `app/auth`

```python
@dataclass(frozen=True)
class Principal:
    tenant_id: UUID
    api_key_id: UUID
    scopes: frozenset[str]

async def authenticate(authorization: str | None) -> Principal: ...
```
- FastAPI dependency; supports `Authorization: Bearer <key>`.
- Repository lookup by prefix, constant-time hash compare, revoked/expiry
  checks, audit event on failure.
- Tenant isolation context (`contextvars`) set here.

### 1.3 `app/tenants`

- `models.py`: `Tenant`, `TenantStatus`.
- `repository.py`: tenant-scoped queries only.
- `service.py`: get tenant, status checks.

### 1.4 `app/policies`

```python
@dataclass(frozen=True)
class TenantPolicy:
    tenant_id: UUID
    allowed_providers: frozenset[str]       # empty = no provider allowed (fail closed)
    allowed_models: frozenset[str]          # empty = all allowed providers
    max_request_bytes: int
    max_context_tokens: int
    monthly_spend_limit_usd: Decimal | None
    request_rate_limit: RateLimitSpec
    token_budget: TokenBudgetSpec | None
    privacy: PrivacyPolicy                    # regions/provider classes allowed
    model_access: dict[str, ModelAccess]      # per-model overrides
```

```python
@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str
    violated_rules: tuple[str, ...]
```

`PolicyEngine.evaluate(request_context, tenant, policy, runtime_state) -> PolicyDecision`
runs **before** any provider call. Pure function; deterministic and unit
tested.

### 1.5 `app/guardrails`

Pipeline order (input):
1. **Deterministic validators** (no NeMo, no LLM):
   - request size, message count, per-message length, encoding/control chars;
   - schema/type validation (already in API layer);
   - language allowlist (optional, deterministic detector);
   - denylist/allowlist regexes from tenant policy;
   - max context tokens estimate.
2. **NeMo input rails** via `Guardrails.check_async(messages, rail_types=[INPUT])`.
3. Map `RailsResult.status`: `PASSED`/`MODIFIED`/`BLOCKED`.

Output pipeline:
1. Response length/format/schema validation (JSON schema for structured output).
2. NeMo output rails via `check_async(messages_with_assistant, rail_types=[OUTPUT])`.
3. Sensitive-data scan (deterministic + NeMo PII flow as configured).
4. Decision: pass, modify, block, or replace with a safe fallback.

`GuardrailDecision` persisted with rail name, status, and a **digest** of the
content (never the raw prompt/response unless tenant opts in).

NeMo adapter boundary:
```python
class NeMoGuardrailService:
    async def check_input(self, messages, config_id) -> GuardrailDecision: ...
    async def check_output(self, messages, config_id) -> GuardrailDecision: ...
    async def shutdown(self) -> None: ...
```
- One `Guardrails` instance per config, cached; configs versioned on disk.
- If NeMo raises, fail closed for the affected rail class and record an
  internal error; deterministic validators still ran first.

**Phase 3 implementation note (2027-01-01):** the sketch above is realised
as `GuardrailsService` (deterministic + orchestration) over
`NemoGuardrailsAdapter` (`app/guardrails/`). In NeMo 0.25 an injected
gateway LLM cannot use the IORails engine, so the adapter selects the
LLMRails engine explicitly via the `Guardrails` facade (ADR-0004
amendment). Settings: `GUARDRAILS_ENABLED` (NeMo on/off; deterministic
always runs), `GUARDRAILS_FAIL_CLOSED`, `GUARDRAILS_TIMEOUT_SECONDS`,
`GUARDRAILS_MAX_MESSAGE_CHARS`, `GUARDRAILS_MAX_OUTPUT_CHARS`,
`NEMO_CONFIG_PATH`. Fail-open (`GUARDRAILS_FAIL_CLOSED=false`) records an
`error` outcome with a warning finding and lets the request proceed on
the deterministic verdict.

### 1.6 `app/routing`

```python
@dataclass(frozen=True)
class RoutingDecision:
    provider: str
    model: str
    category: TaskCategory
    strategy: RoutingStrategy
    policy_result: PolicyDecision
    reason: str
    fallbacks: tuple[FallbackCandidate, ...]
    estimated_cost_usd: Decimal | None
    routing_latency_ms: float
```

Layer A (deterministic) algorithm:
1. Start from tenant allowed providers/models.
2. Filter by required capabilities (from request: tools, vision, structured
   output, context window).
3. Filter by context estimate and request size.
4. Filter by spend/token budget and rate limits (runtime state).
5. Filter by provider health/circuit state.
6. Apply privacy restrictions.
7. If no candidate: deny with a normalized, non-sensitive reason.

Layer B (classification) then picks among survivors:
- `classify(request) -> Classification(category, complexity, latency_preference, cost_preference)`.
- Rules-based first; an LLM classifier may be added behind a flag after the
  baseline is measured.
- Selection strategy: `balanced` (default), `cost`, `latency`, `quality`,
  `fixed`. Strategy affects ranking only within Layer A survivors.

Fallback candidates are the next Layer A survivors, in order, each validated
against policy.

**Phase 4 implementation note (2027-01-01):** realised as
`RoutingService` (classifier + `RoutingEngine`) over the capability
registry in `app/routing/catalog.py` (stub-only until Phase 5 registers
real adapters). Ranking keys are lexicographic per strategy and always
end in `model_id` for replay determinism; `routing_latency_ms` is the
only measured/excluded field. Decisions are persisted to `audit_events`
(`event_type="routing"`, codes/estimates only — no separate table in
this phase). Layer A steps 4–5 (budget/rate runtime state, provider
health/circuit) are Phase 6 wiring points: `RouteRequest` currently
carries only request facts, and the engine's rejection-code list is the
extension point. Fallback *execution* is Phase 6 (reliability); Phase 4
records ordered fallbacks.

### 1.7 `app/providers`

```python
class CapabilitySet:  # chat, tools, vision, structured_output, streaming, context_window
class ProviderRequest: ...   # normalized
class ProviderResponse:      # content, usage, finish_reason, raw metadata
class ProviderAdapter(ABC):
    capabilities: CapabilitySet
    async def generate(self, request: ProviderRequest) -> ProviderResponse: ...
    async def generate_stream(self, request: ProviderRequest) -> AsyncIterator[Chunk]: ...
    def normalize_error(self, exc: Exception) -> GatewayError: ...
```
- Adapters hold no tenant state. Credentials come from server config.
- Per-provider HTTP client with connection pooling and timeouts.
- Custom OpenAI-compatible endpoints configured by server admin; base URLs
  are never client-supplied.

**Phase 5 implementation note (2027-01-01):** one
`OpenAICompatibleAdapter` core (`app/providers/openai_compatible.py`)
serves OpenAI/Gemini/Anthropic/custom via their OpenAI-compatible
surfaces; subclasses differ in base URL, served models, capabilities
(Anthropic: `structured_output=False`). HTTP goes through an injectable
`HttpTransport` (httpx in production, redirects disabled — 3xx is an
error, never followed). Base URLs are validated at construction
(https; http loopback-only; no userinfo) from server env only
(`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`,
`CUSTOM_PROVIDER_BASE_URL`/`_API_KEY`/`_MODELS`,
`PROVIDER_TIMEOUT_SECONDS`); an adapter is built only when its key/config
exists. Error mapping: 429/4xx/malformed-200 → `ProviderError` (502),
5xx/connect → `ProviderUnavailableError` (503), timeout →
`GatewayTimeoutError` (504); unsupported model/parameter rejected
pre-call with no HTTP request. Routing catalog entries for real models
carry registry price/quality fixtures (`app/routing/catalog.py`) —
verify against provider docs before production; Phase 6 owns priced
accounting and retry/failover execution.

### 1.8 `app/reliability`

- `retry.py`: `RetryPolicy(max_attempts, base_delay, max_delay, jitter,
  retryable_errors)`. Retries are bounded and never infinite.
- `circuit_breaker.py`: per-provider state in Redis; `CLOSED/OPEN/HALF_OPEN`;
  configurable thresholds.
- `failover.py`: iterate `RoutingDecision.fallbacks`, respecting the same
  retry policy per provider.
- `timeout.py`: per-call and per-attempt timeouts; cancellation propagated.

### 1.9 `app/usage`

- `token_tracking.py`: count tokens (provider-reported preferred; local
  estimator fallback; never silently pretend an estimate is exact).
- `cost_calculator.py`: `price_lookup(model, pricing_version)` → cost;
  marked `estimated=True`.
- `accounting.py`: write `usage_records` and audit events; idempotent on
  `request_id`.

### 1.10 `app/rate_limiting`

Redis-backed:
- Sliding-window request counters per tenant and per key.
- Token budget counters (estimated tokens).
- Monthly spend counter (estimated cost).
- Atomic Lua scripts for check-and-increment.

Fail behaviour (see `SECURITY.md`):
| Limit class | Redis unavailable | Redis available |
|---|---|---|
| Security (tenant model/provider allowlist, auth) | Not Redis-dependent | Enforced |
| Spend/token budget | **Fail closed**: reject spend-impacting requests | Enforced |
| Request rate limit | Fail open with degraded flag + alert, **unless** tenant is high-risk | Enforced |
| Quota (monthly requests) | Fail closed when a local conservative estimate is available; otherwise reject | Enforced |

### 1.11 `app/observability`

- `metrics.py` — Prometheus counters/histograms; OTel MeterProvider optional.
- `tracing.py` — OTel TracerProvider; spans for auth, policy, guardrails,
  routing, provider call, accounting.
- `audit.py` — append-only audit events (auth, policy, guardrail, admin).

### 1.12 `app/database`

- SQLAlchemy 2.x async models + repositories.
- `session.py`: session/transaction management; tenant scoping helper.
- Migrations via Alembic.

---

## 2. Database Schema (PostgreSQL 16)

```sql
CREATE TABLE tenants (
    id              UUID PRIMARY KEY,
    name            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active',     -- active|suspended|disabled
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE api_keys (
    id              UUID PRIMARY KEY,
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    key_prefix      TEXT NOT NULL UNIQUE,               -- non-secret lookup
    key_hash        TEXT NOT NULL,                      -- HMAC-SHA256 + pepper
    scopes          TEXT[] NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'active',     -- active|revoked|expired
    expires_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at      TIMESTAMPTZ
);
CREATE INDEX idx_api_keys_tenant ON api_keys(tenant_id);

CREATE TABLE tenant_policies (
    tenant_id            UUID PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    allowed_providers    TEXT[] NOT NULL DEFAULT '{}',
    allowed_models       TEXT[] NOT NULL DEFAULT '{}',
    max_request_bytes    INT NOT NULL DEFAULT 1048576,
    max_context_tokens   INT NOT NULL DEFAULT 32000,
    monthly_spend_limit  NUMERIC(12,4),
    request_rate_limit   JSONB NOT NULL,      -- {window_s, max_requests}
    token_budget         JSONB,               -- {period, max_tokens}
    privacy              JSONB NOT NULL DEFAULT '{}',
    model_access         JSONB NOT NULL DEFAULT '{}',
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE provider_configs (
    id            UUID PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,          -- logical provider name
    adapter       TEXT NOT NULL,                 -- openai|gemini|anthropic|custom_openai
    base_url      TEXT,                          -- server-side only
    credential_ref TEXT NOT NULL,                -- env/secret name, not the secret
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE model_configs (
    id              UUID PRIMARY KEY,
    provider_id     UUID NOT NULL REFERENCES provider_configs(id) ON DELETE CASCADE,
    model_name      TEXT NOT NULL,
    capabilities    JSONB NOT NULL,
    context_window  INT,
    pricing_version TEXT NOT NULL,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE(provider_id, model_name)
);

CREATE TABLE pricing_versions (
    version        TEXT PRIMARY KEY,
    effective_from TIMESTAMPTZ NOT NULL,
    prices         JSONB NOT NULL,   -- per model: input/output per-million rates
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE usage_records (
    id              UUID PRIMARY KEY,
    request_id      TEXT NOT NULL UNIQUE,       -- idempotency
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    api_key_id      UUID REFERENCES api_keys(id),
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    input_tokens    INT NOT NULL,
    output_tokens   INT NOT NULL,
    total_tokens    INT NOT NULL,
    latency_ms      INT NOT NULL,
    estimated_cost  NUMERIC(12,6),
    status          TEXT NOT NULL,              -- success|failure|blocked
    failure_reason  TEXT,
    guardrail_result TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_usage_tenant_time ON usage_records(tenant_id, created_at);
CREATE INDEX idx_usage_model_time  ON usage_records(provider, model, created_at);

CREATE TABLE audit_events (
    id          UUID PRIMARY KEY,
    tenant_id   UUID,
    actor       TEXT,                  -- api_key_id or 'system'
    event_type  TEXT NOT NULL,         -- auth|policy|guardrail|admin
    outcome     TEXT NOT NULL,
    metadata    JSONB NOT NULL DEFAULT '{}',  -- redacted
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_tenant_time ON audit_events(tenant_id, created_at);
```

**Row-Level Security:** evaluate policies in Phase 2. At minimum, enable RLS on
`usage_records`, `audit_events`, `api_keys`, and `tenant_policies` with a
`tenant_id` claim set per connection, so a missing application filter cannot
leak cross-tenant rows. RLS is defense in depth, not a substitute for
tenant-scoped queries.

**Data retention:** define retention per table (usage/audit) before production;
no silent indefinite retention.

---

## 3. Configuration Schema

`config.yml` (gateway) and NeMo `config.yml` + Colang files are separate.

Gateway config keys (environment overrides):
```yaml
app: {name, env, log_level, request_id_header}
server: {host, port, workers, timeout_keep_alive}
database: {url, pool_size, max_overflow, pool_timeout}
redis: {url, socket_timeout, max_connections}
security: {api_key_pepper_env, audit_log_enabled}
providers:
  openai: {enabled, api_key_env, base_url, timeout, max_retries}
  gemini: {enabled, api_key_env, timeout, max_retries}
  anthropic: {enabled, api_key_env, timeout, max_retries}
  custom_openai: {enabled, api_key_env, base_url, timeout, max_retries}
routing:
  default_strategy: balanced
  classifier: rules   # rules|llm (llm behind flag)
  cost_aware: true
  latency_aware: true
guardrails:
  nemo_enabled: true
  config_path: configs/nemo
  iorails_enabled: true
  input_flows: [self_check_input, jailbreak_detection_heuristics]
  output_flows: [self_check_output]
  fail_closed: true
rate_limiting:
  backend: redis
  fail_closed_spend: true
  fail_open_rate_limit: true
observability:
  metrics_enabled: true
  tracing_enabled: true
  otlp_endpoint: null
  prometheus_path: /metrics
```

Secrets are referenced by **environment variable name**, never inlined.

---

## 4. Error Model (public)

All errors return:
```json
{
  "error": {
    "code": "tenant_policy_denied",
    "message": "Request violates tenant policy.",
    "type": "policy_error",
    "request_id": "req_..."
  }
}
```
Codes: `invalid_request`, `authentication_required`, `invalid_api_key`,
`api_key_revoked`, `insufficient_scope`, `tenant_policy_denied`,
`model_not_found`, `rate_limit_exceeded`,
`budget_exceeded`, `guardrail_blocked`, `provider_error`,
`provider_unavailable`, `timeout`, `internal_error`,
`idempotency_conflict` (409; see `API_SPEC.md` §7).

Provider-specific details are normalized and never expose provider credentials
or internal URLs.

---

## 5. Concurrency & Performance

- Async FastAPI; one shared event loop per process.
- Bounded provider concurrency (semaphore per provider) to avoid connection
  storms.
- DB pool sized explicitly; no unbounded pools.
- Redis pipelining/Lua for counters.
- NeMo `Guardrails` instance is not thread-safe across configs; use a small
  async lock around config reload, and per-config instances.
- No blocking I/O in async paths.

---

## 6. Idempotency & Accounting Safety

- Clients may send `Idempotency-Key`; gateway stores request hash + result
  reference.
- Usage writes use `request_id` unique constraint for at-least-once safety.
- Estimated costs are labelled `estimated`; pricing version is stored with each
  record.

---

## 7. Testing Hooks

- Fake clock for backoff and rate windows.
- Mock provider HTTP (no real keys).
- In-memory fakes for repository interfaces in unit tests.
- Testcontainers for PostgreSQL/Redis in integration tests.
- NeMo rails tested with deterministic configs and labelled inputs; no real
  safety model required for unit tests.

---

## 8. Implementation Order (interfaces first)

1. `core` (config, exceptions, logging, security) + `database` schema.
2. `auth` + `tenants`.
3. `policies`.
4. `providers` (registry + OpenAI + custom) with contract tests.
5. `guardrails` deterministic layer, then NeMo adapter.
6. `routing` Layer A, then classifier.
7. `reliability` (retry/circuit/failover).
8. `rate_limiting` + `usage` + `observability`.
9. API assembly and end-to-end integration tests.
