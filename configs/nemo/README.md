# NeMo Guardrails configuration (gateway-owned, versioned)

- `config.yml` — IORails flows: `self check input`, `self check output`.
  The `main` model entry is a placeholder; the gateway injects its own
  routed `LLMModel` at runtime (ADR-0004), so no credentials live here.
- `prompts.yml` — self-check task prompts (`user_input` / `bot_response`).
  Changing prompts or thresholds is a safety change: update the labelled
  datasets in `tests/security/` and re-run the evaluation harness
  (`EVALUATION.md`) in the same PR.

Not enabled yet (documented in `config.yml`): jailbreak heuristics/model
and GLiNER-PII NIM. Both need hosted endpoints/models and multilingual
evaluation first; deterministic gateway validators cover those classes in
Phase 3. Upstream heuristic defaults (`lp_threshold 89.79`,
`ps_ppl_threshold 1845.65`) are English-centric starting points from
NeMo's own dataset — never acceptance criteria for this gateway.
