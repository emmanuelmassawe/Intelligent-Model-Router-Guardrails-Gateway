# ADR-0005 — Hybrid Router: Deterministic Layer A, Rules-First Layer B

- **Status:** Proposed (Phase 0, pending approval)
- **Date:** 2027-01-01
- **Related:** PRD FR-05; HLD §7; LLD §1.6; EVALUATION §4

## Context

Routing must be policy-compliant above all (tenant allowlists, capabilities,
budgets, privacy, health) and only then "intelligent" (category, complexity,
cost/latency preference). An LLM classifier adds cost, latency, and
non-determinism, and cannot be evaluated before a baseline exists.

## Decision

We will implement two strictly ordered layers:

- **Layer A (mandatory, deterministic):** filter candidates by tenant
  providers/models → capabilities → context/size → budget/rate runtime state →
  provider health/circuit → privacy. No candidate ⇒ deny. Layer B can never
  override Layer A.
- **Layer B (advisory):** rules-based classifier first (message shape,
  requested format/tools, explicit hints, length signals) producing category,
  complexity, and cost/latency preferences; strategies (`balanced`, `cost`,
  `latency`, `quality`, `fixed`) rank only Layer-A survivors.
- An LLM classifier may be added later **only** if it beats the measured rules
  baseline on the `routing` dataset (EVALUATION §4), behind a feature flag.

## Alternatives Considered

| Option | Cost | Complexity | Security | Reliability | Operational burden | Migration path |
|---|---|---|---|---|---|---|
| **A. Layered, rules-first (selected)** | $0 inference for classification | Medium | Policy enforced before any model judgement | Deterministic, reproducible decisions | Low | Add LLM signal behind flag |
| B. LLM-first classifier | Per-request inference cost | Medium | Classifier output could be prompt-influenced | Non-deterministic; extra failure mode | Medium | Demote to advisory signal |
| C. Always cheapest / always fixed model | Lowest | Lowest | Simple, but capability/context violations likely | Poor fit ⇒ more provider errors | Lowest | Rebuild routing later |

## Consequences

- (+) Explainable, replayable `RoutingDecision` with reason + fallbacks.
- (+) 100% policy compliance is testable as a safety invariant.
- (−) Rules classifier will misclassify some intents; accepted until measured
  data justifies an LLM classifier.

## Verification

- Policy-compliance suite (must be 100%, any violation fails CI).
- Decision-replay determinism test.
- Layer B confusion matrix on labelled `routing` dataset (Phase 4).

## Future Triggers

Measured rules-baseline quality below agreed thresholds, or a demonstrated
cost/latency win from an LLM classifier on our dataset.
