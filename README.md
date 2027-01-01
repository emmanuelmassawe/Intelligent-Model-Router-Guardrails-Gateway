# Intelligent Model Router & Guardrails Gateway

A provider-independent AI infrastructure gateway: one API key, one
OpenAI-compatible API, centralized tenant policy, deterministic + NeMo
Guardrails input/output enforcement, explainable hybrid routing across
multiple LLM providers, usage/estimated-cost accounting, and full
observability. Architecture: modular monolith (Python + FastAPI).

> **Status (2027-01-01): Phase 0 — Discovery & Architecture.**
> Design documents are drafted (v0.1) and **awaiting human approval**.
> No application code exists yet; nothing is deployed; no benchmarks have
> been run and no readiness is claimed.

## Phase 0 documents

| Document | Contents |
|---|---|
| [`agent.md`](agent.md) | Master engineering plan (governing) |
| [`AGENTS.md`](AGENTS.md) | Project engineering rules & technology baseline |
| [`PRD.md`](PRD.md) | Product requirements FR-01…FR-10, goals, risks |
| [`HLD.md`](HLD.md) | High-level architecture & trade-offs |
| [`LLD.md`](LLD.md) | Interfaces, database schema, config, error model |
| [`SECURITY.md`](SECURITY.md) | Threat model & controls |
| [`EVALUATION.md`](EVALUATION.md) | Measurement plan (no fabricated results) |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | Environments, Render free-tier limits, runbooks |
| [`API_SPEC.md`](API_SPEC.md) | HTTP contract (design only) |
| [`PHASE_PLAN.md`](PHASE_PLAN.md) | Phases 0–7 roadmap & acceptance criteria |
| [`docs/architecture-diagram.md`](docs/architecture-diagram.md) | Consolidated Mermaid diagrams |
| [`docs/adr/`](docs/adr/) | Architecture Decision Records (0000 template, 0001–0008) |

## Next step

Human review and approval of the Phase 0 set (see `HLD.md` §12 open questions
and `PRD.md` §11). Phase 1 (Project Foundation) starts only after approval.

## License

MIT — see [`LICENSE`](LICENSE).
