# ADR-0008 — Streaming Deferred (Synchronous v1)

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** PRD §3; LLD §1.7; API_SPEC §3.1/§8; SECURITY T17

## Context

Streaming (SSE/chunked) interacts with output guardrails (a blocked token
stream may already have leaked text), token/cost accounting (usage arrives at
the end, or never on disconnect), retries/failover (cannot transparently
restart a half-sent stream), and client-cancellation semantics. The
`ProviderAdapter` interface reserves `generate_stream`, and NeMo's injected
model contract already requires `stream_async`, but none of that settles the
gateway policy questions.

## Decision

We will ship the initial gateway **synchronous only**: `stream: true` is
rejected with `400 invalid_request`. Streaming is designed (interface +
NeMo contract) but not exposed until its accounting, cancellation, and
output-validation design is approved in a superseding ADR.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Defer streaming (selected)** | $0 | Low now | Output fully validated before any bytes reach client | Simple retries/failover/accounting | Low | Add streaming behind adapter interface later |
| B. Stream now, validate after | Low | High | Partial unsafe content may reach client before block | Broken streams on failover; accounting gaps | Medium | Tighten later = breaking behaviour change |

## Consequences

- (+) First milestone has airtight output-guardrail and accounting semantics.
- (−) Clients needing token streaming wait; documented deviation (API_SPEC §8).

## Verification

- API test: `stream:true` ⇒ 400 with documented code.
- Superseding ADR (pre-implementation) must define: partial-content policy,
  disconnect accounting, timeout/cancellation, fallback rules mid-stream.

## Future Triggers

Explicit product requirement for streaming, with the superseding ADR approved.
