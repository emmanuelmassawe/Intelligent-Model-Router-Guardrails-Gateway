# SECURITY — Threat Model & Controls

**Version:** 0.1 (Phase 0 draft, pending approval)
**Date:** 2027-01-01
**Status:** Pre-implementation. Controls are design commitments; verification
tests are mandatory before any production-readiness claim.

---

## 1. Security Principles

1. **Defense in depth.** NeMo is one layer, not the security architecture.
2. **Fail closed for safety and money.** When enforcement state is uncertain,
   reject the request rather than allow uncontrolled spend or unsafe output.
3. **Least privilege.** Keys carry scopes; tenants see only their data.
4. **Data minimization.** Do not store plaintext keys or unnecessary prompts.
5. **Explicit trust boundaries.** Clients, gateway, providers, Redis, database.
6. **Verifiable controls.** Every threat has a named verification test.

---

## 2. Trust Boundaries

| Boundary | Threat |
|---|---|
| Client ↔ Gateway | Stolen/leaked API key, replay, tampered request. |
| Gateway ↔ Providers | Credential leakage, SSRF, malicious provider response. |
| Gateway ↔ Redis | Compromised cache revealing limits/health state. |
| Gateway ↔ PostgreSQL | Cross-tenant data leakage, DB compromise. |
| Gateway ↔ NeMo | Malicious rail config, unsafe prompt injection via rails. |
| Logs/Metrics ↔ Operators | Sensitive data in telemetry. |

---

## 3. Threat Model

| # | Threat | Attack surface | Impact | Mitigation | Verification test | Residual risk |
|---|---|---|---|---|---|---|
| T01 | API key theft | Network, logs, client code | Impersonation, spend, data access | HMAC hash + pepper, prefix lookup, scopes, expiry, revocation, audit | `security/test_api_keys.py`: wrong key, revoked key, expired key, timing-safe compare | Pepper compromise requires key reissue |
| T02 | Cross-tenant data leakage | DB queries, cache keys, logs | Privacy breach, compliance violation | Tenant-scoped repositories, contextvar tenant, RLS, cache key namespacing | `security/test_tenant_isolation.py`: tenant A cannot read B's usage/keys/audit | Application bug bypassing filters; RLS mitigates |
| T03 | Prompt injection | User input to LLM | Unsafe output, data exfiltration, tool abuse | NeMo input rails + deterministic heuristics; no tool execution in v1 | `security/test_prompt_injection.py` with labelled set | No guardrail catches 100%; measure FP/FN |
| T04 | Jailbreak | Adversarial prompts | Safety policy bypass | NeMo jailbreak heuristics/model; thresholds tuned on our dataset | `security/test_jailbreak.py` | Threshold trade-off; English-centric defaults |
| T05 | Malicious model output | Provider response | Harmful content, PII leakage | NeMo output rails + PII scan + format validation | `security/test_output_guardrails.py` | Novel harmful content not in rails |
| T06 | SSRF | Client-supplied URLs / provider base URLs | Internal network access | Base URLs server-side only; URL allowlist; block private ranges | `security/test_ssrf.py`: client URL fields rejected | Misconfigured admin provider URL |
| T07 | Provider credential leakage | Logs, errors, DB, env | Account compromise | Credentials by env ref only; redact errors; no provider keys in DB | `security/test_secret_leakage.py`: grep logs/errors for key patterns | Operator misconfiguration |
| T08 | Denial of service | High-volume requests | Availability loss, cost spike | Rate limits, quotas, bounded concurrency, timeouts | `security/test_dos.py`: load with limits | Free-tier resource caps |
| T09 | Rate-limit bypass | Key rotation, header spoofing, distributed clients | Uncontrolled spend | Limits per tenant + per key; tenant is the hard ceiling | `security/test_rate_limit_bypass.py` | Tenant-level spend limit is the ultimate control |
| T10 | Cost exhaustion | Many/large requests | Financial loss | Spend budget, token budget, max context, fail closed | `security/test_budget_exhaustion.py` | Estimation error between check and provider billing |
| T11 | Redis compromise | Cache introspection | Limit bypass, health spoofing | No sensitive payloads in Redis; signed/validated state; DB is source of truth | `security/test_redis_state.py` | Attacker with Redis write can disturb limits; DB/tenant ceilings remain |
| T12 | Database compromise | SQL injection, credential theft | Full data exposure | Parameterized ORM, least-privilege DB user, RLS, no plaintext keys | `security/test_db_controls.py` | Backup/analytics copies must be protected |
| T13 | Log-based data leakage | Logs, traces, metrics | Privacy breach | Redaction filters, no auth headers, no raw prompts, digest-only | `security/test_log_redaction.py` | Future log statements must use safe helpers |
| T14 | Supply-chain vulnerabilities | Dependencies | RCE, data theft | Pinned deps, lockfile, `pip-audit`, container scan, minimal base image | CI security job; `test_dependency_scan` gate | Zero-days in dependencies |
| T15 | Guardrail bypass via config | Rail config changes | Silent safety loss | Versioned rail configs, review, tests on config change, audit | `test_guardrail_config_change.py` | Misconfigured thresholds |
| T16 | Admin/privilege abuse | Admin API, seed scripts | Tenant policy changes | Admin authn/z, audit events, least privilege | `security/test_admin_authz.py` | Insider threat |
| T17 | Streaming abuse (future) | Chunked responses | Accounting gaps, cancellation abuse | Deferred until designed; idempotency + cancellation plan | N/A until streaming | Out of scope initially |

---

## 4. Fail-Closed / Fail-Open Policy

| Control | State source | When unavailable | Behaviour |
|---|---|---|---|
| Authentication | PostgreSQL | DB down | Fail closed (401/503) |
| Tenant policy allowlists | PostgreSQL | DB down | Fail closed (deny model access) |
| Context/size limits | Local | n/a | Always enforced |
| Input/output deterministic rails | Local | n/a | Always enforced |
| NeMo rails | In-process | NeMo error | Fail closed for that rail class; request rejected or safe fallback |
| Spend/token budget | Redis | Redis down | **Fail closed** (reject spend-impacting requests) |
| Request rate limit | Redis | Redis down | Fail open with alert for normal tenants; fail closed for high-risk tenants |
| Monthly quota | Redis + DB | Redis down | Fail closed if a conservative local estimate exists; else reject |
| Provider health/circuit | Redis | Redis down | Use last known state; conservative half-open |

Rationale: financial and safety controls must not silently degrade; availability
limits may degrade with alerting to avoid total outage.

---

## 5. Secrets Management

- Secrets only in environment/secret manager; never in repo, DB, logs, or
  metrics.
- DB stores `credential_ref` (environment variable name), not the credential.
- `.env.example` lists variable names and dummy values.
- Pre-commit secret scan; CI dependency and container scans.
- Pepper for API key hashing is a dedicated secret, rotated via reissue runbook.

---

## 6. API Key Lifecycle

1. Admin generates key → plaintext shown once, hash stored with prefix.
2. Key carries scopes and optional expiry.
3. Revocation sets `status=revoked`; verification fails immediately.
4. Rotation = issue new + revoke old; no in-place edits.
5. All auth outcomes emit audit events.

---

## 7. Tenant Isolation Design

- `contextvars` tenant context set at authentication.
- Repositories require an explicit tenant scope; no unscoped query helpers.
- Cache keys include tenant ID.
- RLS policies as defense in depth (Phase 2 evaluation).
- Tests assert cross-tenant access fails at API, repository, and cache layers.

---

## 8. Supply Chain

- `uv.lock` / `requirements.lock` pinned.
- CI: `pip-audit`, container image scan, SBOM generation.
- Minimal Docker base (slim Python), non-root user, read-only filesystem where
  possible.
- NeMo pinned to `0.25.0`; upgrades require a compatibility review.

---

## 9. Security Test Suite (minimum)

- Invalid/revoked/expired keys.
- Cross-tenant read/write attempts.
- Prompt injection and jailbreak labelled sets.
- SSRF attempt via client-supplied URLs.
- Rate-limit bypass and budget exhaustion.
- Log/error secret leakage.
- Dependency and container scans.
- Admin authorization.

No production-readiness claim without these passing and being reviewed.
