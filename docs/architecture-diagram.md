# Architecture Diagram — Intelligent Model Router & Guardrails Gateway

**Version:** Phase 0 draft v0.1 (2027-01-01), pending approval.
Consolidated standalone view; authoritative narrative lives in `HLD.md`
(§1 context, §2 lifecycle, §4 NeMo, §7 router, §10 topology). If this diagram
and `HLD.md`/`LLD.md` disagree, the narrative documents win and this file must
be fixed in the same change.

---

## 1. System Context

```mermaid
flowchart LR
    Client["Client application<br/>(gateway API key)"]
    subgraph GW["Gateway — modular monolith (one FastAPI process)"]
        API["API layer<br/>/v1/chat/completions"]
        AUTH["Auth + tenant<br/>context"]
        POL["Tenant policy<br/>engine"]
        ING["Input guardrails<br/>deterministic + NeMo IORails"]
        RT["Hybrid router<br/>Layer A policy → Layer B rules"]
        OUT["Output guardrails<br/>deterministic + NeMo IORails"]
        ACC["Usage / cost<br/>accounting"]
    end
    PG[("PostgreSQL 16<br/>system of record")]
    REDIS[("Redis 7<br/>limits / health / idempotency")]
    OBS["Prometheus · OTel<br/>traces/metrics · audit"]
    PROV["OpenAI · Gemini · Anthropic<br/>custom OpenAI-compatible"]

    Client -->|"HTTPS + Bearer key"| API
    API --> AUTH --> POL --> ING --> RT --> PROV --> OUT --> ACC --> API
    ING -.->|"injected LLMModel<br/>(self-check rails)"| RT
    API --> PG
    API --> REDIS
    GW --> OBS
```

Trust invariant: **no provider call before auth, policy, and input guardrails**
(HLD §2, SECURITY §1).

## 2. Request Lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI
    participant POL as Policy
    participant ING as Input rails
    participant RT as Router
    participant PR as Provider
    participant OUT as Output rails
    C->>API: POST /v1/chat/completions
    API->>API: authenticate key, resolve tenant
    API->>POL: evaluate tenant policy
    POL-->>API: allow / deny (pre-call)
    API->>ING: deterministic + NeMo INPUT check_async
    alt blocked
        API-->>C: 403 guardrail_blocked
    else passed/modified
        API->>RT: Layer A filter → Layer B classify
        RT-->>API: provider, model, fallbacks, reason
        API->>PR: generate (timeout/retry/breaker)
        PR-->>API: completion + usage
        API->>OUT: validate + NeMo OUTPUT check_async
        API->>API: record usage, estimated cost, audit
        API-->>C: normalized completion
    end
```

## 3. Deployment Topology (initial)

```mermaid
flowchart LR
    LB["Platform proxy / LB<br/>(TLS)"] --> API["FastAPI + uvicorn<br/>(Docker, non-root)"]
    API --> PG[("PostgreSQL 16")]
    API --> REDIS[("Redis 7")]
    API -->|"HTTPS<br/>(server-held credentials)"| P["LLM providers"]
    API -.->|"OTLP / scrape"| O["Prometheus · Grafana"]
```

Free-tier (Render) is a dev/demo sandbox only — sleep, disposable data, and
capacity limits are documented in `DEPLOYMENT.md` §5. No NeMo sidecar service
in the initial architecture (ADR-0004).
