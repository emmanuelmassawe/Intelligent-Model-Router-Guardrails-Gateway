# ADR-0006 — Provider Abstraction via Capability Adapters

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** PRD FR-06/FR-07; HLD §6; LLD §1.7; API_SPEC §8

## Context

OpenAI, Gemini, Anthropic, and custom OpenAI-compatible endpoints differ in
parameter support, error shapes, and capability sets (tools, vision,
structured output, context window, streaming). Routing needs machine-readable
capabilities; clients need one normalized error model; SSRF rules forbid
client-supplied base URLs.

## Decision

We will define one async `ProviderAdapter` interface
(`capabilities`, `generate`, `generate_stream`, `normalize_error`) with
adapters for OpenAI, Gemini, Anthropic, and custom OpenAI-compatible
endpoints. Adapters hold no tenant state; credentials come from server config
by env-var reference; base URLs are server-configured only. Unsupported
parameters are rejected explicitly. Contract tests with mocked HTTP validate
every adapter (no real keys in tests).

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Capability adapters (selected)** | Low | Medium | Credentials/URLs server-side only; normalized errors leak nothing | Per-provider timeouts/retries/circuit state | Low | Add adapter without touching routing/API |
| B. Pass-through proxy per provider | Lowest | Low | Provider errors/params leak through; policy hard to enforce uniformly | Upstream drift breaks clients | Low | Rewrite clients |
| C. Single generic HTTP forwarder | Low | Medium | SSRF risk if URLs flexible; capability matching impossible | Brittle error mapping | Low | Rebuild |

## Consequences

- (+) Router matches on declared capabilities; failover candidates are valid
  by construction.
- (+) Provider drift is contained in one adapter + its contract tests.
- (−) Each new provider/capability needs adapter + tests work; parameter
  surface is the common subset (documented deviations, API_SPEC §8).

## Verification

- Per-adapter contract tests (success, 429, 5xx, timeout, malformed body,
  unsupported parameter ⇒ explicit error).
- SSRF tests: client-supplied URL fields rejected (SECURITY T06).

## Future Triggers

Streaming enablement (ADR-0008 supersession), embeddings/image/audio APIs,
or a provider whose model breaks the normalized request shape.
