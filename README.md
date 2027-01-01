# Intelligent Model Router & Guardrails Gateway

A provider-independent AI infrastructure gateway: one API key, one
OpenAI-compatible API, centralized tenant policy, deterministic + NeMo
Guardrails input/output enforcement, explainable hybrid routing across
multiple LLM providers, usage/estimated-cost accounting, and full
observability. Architecture: modular monolith (Python + FastAPI).

> **Status (2027-01-01): Phase 1 — Project Foundation (skeleton implemented,
> awaiting review).** Phase 0 design documents (`agent.md`, `PRD.md`, …) are
> approved drafts in this repository. Phase 1 adds the runnable skeleton
> only — no business logic, no deployment, no real provider keys, and no
> benchmark/readiness claims.

## What's implemented (Phase 1)

- `app/` modular-monolith skeleton (HLD §3): `core`, `api/v1`, `database`,
  plus boundary packages for `auth`, `tenants`, `policies`, `guardrails`,
  `routing`, `providers`, `reliability`, `usage`, `rate_limiting`,
  `observability` — each documented with its owning phase, no logic yet.
- FastAPI app factory (`app/main.py`) with `GET /health` (200) and an honest
  skeleton `GET /ready` (503 until Phase 2 wires dependencies).
- Typed `Settings` from the process environment (`.env.example` template),
  JSON structured logging, structured exception base.
- PostgreSQL/Alembic setup: baseline migration applying from an empty DB.
- Tooling: `uv` locked dependencies (`uv.lock`), `ruff`, `mypy` (strict for
  `app/`), `pytest`, import-linter boundary contracts (`.importlinter`),
  Dockerfile (non-root; CI-built), `docker-compose.yml` (dev PostgreSQL 16 +
  Redis 7), GitHub Actions CI (Python 3.11 + 3.12 matrix).

Locally verified on Python 3.11.2 (2027-01-01): `ruff check`/`format` clean,
`mypy` clean, import-linter 3/3 contracts kept, **28 tests passed**, Alembic
upgrade on an empty SQLite database, and a live uvicorn `/health` smoke test.
GitHub Actions run `53120209882` passed fully: Python 3.11 + 3.12 matrices
(lint/format/types/boundaries/tests, Alembic on PostgreSQL 16) and the Docker
image build. (The first CI run caught — and we fixed — a Dockerfile
HEALTHCHECK parse error.) This sandbox has no Docker daemon or Python 3.12,
so those two items are verified via CI rather than locally.

## Development quickstart

Prerequisites: Python 3.11–3.13 (3.12 target) and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync                                   # locked install into .venv
uv run pytest                             # foundational tests
uv run uvicorn app.main:app --reload      # skeleton API on :8000 (/health)
```

Optional local infrastructure and database (gets fully used from Phase 2):

```bash
docker compose up -d                      # PostgreSQL 16 + Redis 7 (dev only)
cp .env.example .env                      # dummy local values only
DATABASE_URL=postgresql+psycopg://gwg:devonly_local_change_me@localhost:5432/gwg \
  uv run alembic upgrade head
uv run --env-file .env uvicorn app.main:app --reload
```

Quality gates (same commands as CI):

```bash
uv run ruff check app tests migrations
uv run ruff format --check app tests migrations
uv run mypy app tests
uv run lint-imports
uv run pytest
```

Note: `nemoguardrails==0.25.0` is intentionally **not** installed yet — it is
a Phase 3 dependency (see ADR-0004), avoiding its heavy `fastembed`/
`onnxruntime` footprint until the guardrails engine is built.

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
| [`API_SPEC.md`](API_SPEC.md) | HTTP contract (design only until Phase 2+) |
| [`PHASE_PLAN.md`](PHASE_PLAN.md) | Phases 0–7 roadmap & acceptance criteria |
| [`docs/architecture-diagram.md`](docs/architecture-diagram.md) | Consolidated Mermaid diagrams |
| [`docs/adr/`](docs/adr/) | Architecture Decision Records (0000 template, 0001–0008) |

## Next step

Human review of the Phase 1 skeleton. Phase 2 (Gateway Core: auth, tenancy,
policy-before-call, real readiness) starts only after approval — see the
gate table in `PHASE_PLAN.md`.

## License

MIT — see [`LICENSE`](LICENSE).
