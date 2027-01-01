# API_SPEC — Gateway HTTP Contract

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Status:** Contract design; Phase 2 implements `/health`, `/ready`, `/v1/models`, and `/v1/chat/completions` against the stub provider (`stream`/`tools` rejected until their phases).
Schema changes must update this file before code changes (see `AGENTS.md` §7).
Companion: `LLD.md` §4 (error model), `PRD.md` FR-01…FR-10.

---

## 1. Conventions

- Base path: `/v1` (except `/health`, `/ready`, `/metrics`).
- Transport: HTTPS in any non-local environment.
- Format: JSON. OpenAI-compatible shapes where practical; deviations are
  documented in §8.
- Every request: `Authorization: Bearer <gateway_api_key>` (except health).
- Every request gets a `request_id` (`req_…`); response echoes it in the
  `X-Request-Id` header and in error bodies.
- Optional header: `Idempotency-Key: <client-supplied>` (see §7).
- Costs are always labelled **estimates**; amounts are USD decimal strings to
  avoid float ambiguity in money-adjacent values.

---

## 2. Authentication & Scopes

| Scope | Allows |
|---|---|
| `chat:completions` | `POST /v1/chat/completions` |
| `models:read` | `GET /v1/models` |
| `usage:read` | `GET /v1/usage` (own tenant only) |
| `admin` | Tenant/key administration (planned; see §6) |

Missing/invalid/revoked/expired key ⇒ `401` with code `invalid_api_key` or
`api_key_revoked`. Auth outcomes are audit-logged. Keys are identified by
non-secret prefix + HMAC hash server-side; plaintext never stored (LLD §1.1).

---

## 3. Endpoints

### 3.1 `POST /v1/chat/completions`

Creates a completion through the full pipeline:
auth → tenant policy → input guardrails → routing → provider → output
guardrails → accounting. **No provider call happens before policy and input
guardrails pass** (HLD §2).

Request (OpenAI-compatible subset):

```json
{
  "model": "auto",
  "messages": [
    {"role": "system", "content": "You are helpful."},
    {"role": "user", "content": "Summarize this report."}
  ],
  "temperature": 0.7,
  "max_tokens": 512,
  "response_format": {"type": "text"},
  "tools": [],
  "routing": {"strategy": "balanced"},
  "stream": false
}
```

| Field | Rules |
|---|---|
| `model` | `"auto"` (router selects within tenant policy) or a specific allowed model name. Specific model still subject to tenant policy, capabilities, budget. |
| `messages` | Required, non-empty; roles `system|user|assistant|tool`; size/count limits from tenant policy (deterministic validation). |
| `temperature`, `max_tokens` | Optional; validated ranges; unsupported provider parameters are rejected explicitly, never silently dropped. |
| `response_format` | `{"type":"text"}` or `{"type":"json_object"}` (+ schema where supported by the chosen provider); validated on output. |
| `tools` | Optional; requires a tools-capable model (Layer A). Tool **execution** is out of scope initially; tool-call rails/fail-closed behaviour per `SECURITY.md`. |
| `routing.strategy` | `balanced` (default) \| `cost` \| `latency` \| `quality` \| `fixed`. Affects ranking **within** policy survivors only. |
| `stream` | Must be `false` in the initial implementation; `true` ⇒ `400 invalid_request` until the streaming ADR is superseded (see `docs/adr/0008-streaming-deferred.md`). |

Success response (normalized):

```json
{
  "id": "chatcmpl-gwg-…",
  "object": "chat.completion",
  "created": 1798761600,
  "model": "gpt-…",
  "provider": "openai",
  "choices": [
    {"index": 0, "message": {"role": "assistant", "content": "…"},
     "finish_reason": "stop"}
  ],
  "usage": {"prompt_tokens": 42, "completion_tokens": 18, "total_tokens": 60},
  "gateway": {
    "request_id": "req_…",
    "routing": {
      "strategy": "balanced",
      "category": "summarization",
      "reason": "…",
      "fallback_candidates": ["…"]
    },
    "guardrails": {"input": "passed", "output": "passed"},
    "estimated_cost_usd": "0.000300",
    "cost_estimate": true
  }
}
```

Notes:

- If input rails **modify** content, the modified content is what is sent to
  the provider and `guardrails.input` reports `"modified"`.
- If output rails block, the client receives a `403 guardrail_blocked` error
  (no partial content), and usage/audit record the block.
- `usage` tokens: provider-reported when available; otherwise a labelled local
  estimate (never presented as exact — see LLD §1.9).

### 3.2 `GET /v1/models`

Lists models **visible to the calling tenant** (policy-filtered), with:

```json
{"object":"list","data":[
  {"id":"gpt-…","provider":"openai","object":"model",
   "capabilities":{"chat":true,"tools":true,"vision":false,
                   "structured_output":true,"streaming":false},
   "context_window":128000}
]}
```

### 3.3 `GET /v1/usage`

Own-tenant usage only. Query: `from`, `to` (ISO timestamps), `limit`, `cursor`.

```json
{"data":[
  {"request_id":"req_…","provider":"openai","model":"gpt-…",
   "input_tokens":42,"output_tokens":18,"total_tokens":60,
   "estimated_cost_usd":"0.000300","cost_estimate":true,
   "latency_ms":812,"status":"success","created_at":"2027-01-01T00:00:00Z"}
],
 "next_cursor": null}
```

Cross-tenant access is impossible by construction (tenant from key) and tested
(`SECURITY.md` T02).

### 3.4 `GET /health` / `GET /ready` / `GET /metrics`

Unauthenticated liveness; readiness reflects DB/Redis/NeMo-config state.
`/metrics` is Prometheus text format and must be network-restricted in real
deployments. Semantics in `DEPLOYMENT.md` §7.

---

## 4. Error Model

All errors (see also `LLD.md` §4):

```json
{"error":{"code":"tenant_policy_denied","message":"Request violates tenant policy.",
          "type":"policy_error","request_id":"req_…"}}
```

| HTTP | `code` | Meaning |
|---|---|---|
| 400 | `invalid_request` | Schema/range/unsupported-parameter validation failed |
| 401 | `authentication_required` / `invalid_api_key` / `api_key_revoked` | Auth failed |
| 403 | `tenant_policy_denied` | Model/provider/budget/privacy policy violation |
| 403 | `insufficient_scope` | API key lacks the scope this operation requires |
| 403 | `guardrail_blocked` | Input or output rails blocked the request |
| 404 | `model_not_found` | Requested model not in tenant-visible catalog |
| 429 | `rate_limit_exceeded` | Request rate limit exceeded (includes `Retry-After`) |
| 429 | `budget_exceeded` | Token/spend budget exhausted |
| 502 | `provider_error` | Provider failed after bounded retries/failover |
| 503 | `provider_unavailable` | No healthy policy-compliant provider |
| 503 | `internal_error` | Gateway dependency unavailable (fail-closed cases) |
| 504 | `timeout` | Provider/gateway timeout |

Error messages are normalized and non-sensitive: no provider credentials,
internal URLs, stack traces, or other tenants' data. Whether a 403 says
"policy" vs "guardrail" is intentional (different remediation); details beyond
that are not revealed.

---

## 5. Headers

| Header | Direction | Notes |
|---|---|---|
| `Authorization: Bearer …` | request | Gateway API key |
| `X-Request-Id` | both | Generated if absent; echoed |
| `Idempotency-Key` | request (optional) | Safe retries; see §7 |
| `Retry-After` | response (429) | Seconds |
| `X-Gateway-Model`, `X-Gateway-Provider` | response | Actual routed model/provider (mirrors body fields) |

---

## 6. Planned Administration (not initial public API)

Tenant provisioning path is an open Phase 0 question (HLD §12 Q5). Options:
seed scripts (initial) → authenticated admin API later. Any admin surface
requires the `admin` scope, audit events, and the tests in `SECURITY.md` T16.
No public signup is planned.

---

## 7. Idempotency & Retries (client guidance)

- Sending the same `Idempotency-Key` with the same body replays/returns the
  original result instead of double-spending; same key with a different body
  ⇒ `409` (code `idempotency_conflict`, added to LLD §4 when implemented).
- Clients may safely retry `429` (respect `Retry-After`), `502`, `503`, `504`
  with backoff; never retry other 4xx without changing the request.

---

## 8. Known Deviations from OpenAI API (initial)

- `stream: true` unsupported (deferred; ADR-0008).
- Provider-specific parameters outside the normalized surface are rejected
  rather than passed through.
- `model: "auto"` is gateway-specific (routing); named models are
  tenant-policy-filtered.
- `gateway` object in responses is gateway-specific metadata.
- Errors use the gateway error envelope, not OpenAI's upstream error passthrough.

---

## 9. Versioning

- Path version `/v1`; breaking changes require `/v2` or an ADR + migration note.
- Additive fields are non-breaking. `estimated_cost_usd` semantics never change
  silently (pricing version recorded per usage record).
