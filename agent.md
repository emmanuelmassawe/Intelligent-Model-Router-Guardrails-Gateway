# MASTER ENGINEERING PLAN
## Intelligent Model Router & Guardrails Gateway

**Project Type:** Production-Grade AI Infrastructure Platform  
**Architecture:** Modular Monolith  
**Backend:** Python + FastAPI  
**Guardrails:** NVIDIA NeMo Guardrails  
**Database:** PostgreSQL  
**Cache & Rate Limiting:** Redis  
**Deployment:** Render  
**CI/CD:** GitHub Actions  
**Testing:** Pytest  
**Observability:** OpenTelemetry + Prometheus + Grafana

---

# 1. ROLE AND ENGINEERING EXPECTATIONS

You are acting as a Senior AI Infrastructure Engineer, Backend Architect, Security Engineer, and MLOps Engineer.

Your responsibility is to design and implement a production-grade Intelligent Model Router & Guardrails Gateway.

This is not a tutorial, toy application, or simple LLM chatbot.

Build a reusable AI infrastructure platform that sits between client applications and multiple LLM providers.

The platform must provide:

- Provider-independent LLM access.
- Intelligent model routing.
- Input and output guardrails.
- Centralized authentication and authorization.
- Tenant-level policies.
- Request and token usage tracking.
- Cost optimization.
- Provider failover.
- Rate limiting and quotas.
- Security enforcement.
- Observability.
- Evaluation and benchmarking.

The architecture must support future integration with RAG platforms, AI agents, enterprise applications, and Voice AI systems.

## Mandatory Engineering Rules

1. Production-grade implementation only.
2. Architecture before implementation.
3. Modular code with clear separation of concerns.
4. No unnecessary microservices.
5. No unnecessary abstractions or overengineering.
6. Security must be enforced independently of model decisions.
7. Every critical component must have automated tests.
8. No fabricated benchmark results.
9. No hardcoded secrets.
10. No destructive operations without explicit approval.
11. No paid cloud resources or GPU deployments without explicit approval.
12. Do not silently change approved architecture.
13. Document architecture decisions and trade-offs.
14. Never claim production readiness without evidence.

Use engineering judgment. Explain important decisions rather than blindly following instructions.

---

# 2. BUSINESS PROBLEM

Organizations increasingly use multiple LLM providers.

However, integrating each provider separately creates several problems:

- Different APIs and request formats.
- Uncontrolled LLM spending.
- Poor visibility into token consumption.
- Lack of centralized security policies.
- Prompt injection and malicious input risks.
- Inconsistent response validation.
- Provider outages and rate limits.
- No centralized model selection.
- Difficulty enforcing tenant-level restrictions.
- Vendor lock-in.

## Proposed Solution

Build a centralized gateway that provides a unified API for accessing multiple LLM providers.

The gateway will inspect requests, enforce security policies, determine the appropriate model, execute inference, validate responses, and record usage.

Applications should not need to implement individual provider integrations or security controls repeatedly.

---

# 3. SYSTEM REQUIREMENTS

## 3.1 Functional Requirements

### FR-01: Unified API

Provide a provider-independent API.

Initial endpoints:

- POST /v1/chat/completions
- GET /v1/models
- GET /v1/usage
- GET /health
- GET /ready
- GET /metrics

Use OpenAI-compatible request and response formats where practical.

Document compatibility limitations explicitly.

### FR-02: Authentication

Implement:

- API key authentication.
- Secure API key hashing.
- Tenant identification.
- Key revocation.
- Key permissions.
- Request authentication.
- Authentication audit events.

Never store plaintext API keys.

### FR-03: Tenant Policy Engine

Support tenant-level configuration:

- Allowed providers.
- Allowed models.
- Maximum request size.
- Maximum context tokens.
- Monthly spending limits.
- Request rate limits.
- Data privacy restrictions.
- Model access permissions.

Policy enforcement must happen before model execution.

### FR-04: Input Guardrails

Integrate NVIDIA NeMo Guardrails.

Evaluate:

- Prompt injection.
- Jailbreak attempts.
- Sensitive information.
- Disallowed content.
- Input validation.
- Excessive input length.
- Malicious or suspicious instructions.

Use deterministic validation and explicit policy enforcement alongside NeMo.

Do not assume that NeMo alone provides complete security.

### FR-05: Intelligent Model Router

Implement hybrid routing.

The router must combine deterministic policy rules with optional intelligent request classification.

Possible request categories:

- General conversation.
- Summarization.
- Classification.
- Information extraction.
- Coding.
- Reasoning.
- Translation.
- Structured generation.

Routing decisions may consider:

- Task category.
- Complexity.
- Required capabilities.
- Context window.
- Latency requirements.
- Cost constraints.
- Provider availability.
- Tenant restrictions.

The routing engine must never override security restrictions, tenant policies, or spending limits.

Start with a deterministic baseline before implementing intelligent classification.

### FR-06: Provider Abstraction

Create independent provider adapters.

Initial provider integrations:

- OpenAI.
- Google Gemini.
- Anthropic.

Support custom OpenAI-compatible endpoints.

A self-hosted inference endpoint may be configured later through the same provider abstraction.

Do not assume all providers support identical parameters or features.

Implement capability validation and normalize provider-specific errors.

### FR-07: Provider Failover

Implement:

- Configurable retries.
- Exponential backoff.
- Retry limits.
- Timeout handling.
- Provider health tracking.
- Fallback model selection.
- Circuit breaker.

Do not retry requests indefinitely.

Avoid automatic retries for non-idempotent operations unless their behavior is safe.

Do not silently change models when doing so violates the requested capabilities or tenant policy.

### FR-08: Usage and Cost Tracking

Track:

- Tenant ID.
- API key ID.
- Provider.
- Model.
- Input tokens.
- Output tokens.
- Total tokens.
- Request latency.
- Estimated cost.
- Request status.
- Failure reason.
- Timestamp.

Provider pricing must be configurable and versioned.

Mark estimated costs as estimates, not actual billing figures.

### FR-09: Rate Limiting

Implement:

- Per-tenant rate limits.
- Per-API-key rate limits.
- Request quotas.
- Token budgets.
- Monthly spending limits.

Use Redis for distributed counters.

Define behavior when Redis becomes unavailable.

Fail closed for critical financial or security restrictions where safe enforcement cannot otherwise be guaranteed.

### FR-10: Output Guardrails

Validate model responses before returning them.

Evaluate:

- Sensitive data leakage.
- Disallowed content.
- Response format.
- Structured output validation.
- Citation or reference validation when applicable.
- Maximum response length.

Record guardrail decisions without unnecessarily storing sensitive prompts or responses.

---

# 4. NON-FUNCTIONAL REQUIREMENTS

The system must consider:

### Security
- Tenant isolation.
- Secure secret management.
- API key hashing.
- Input validation.
- Output validation.
- SSRF protection.
- Prompt injection defenses.
- Data minimization.
- Audit logging.
- Dependency vulnerability scanning.

### Reliability
- Bounded retries.
- Provider failover.
- Timeouts.
- Circuit breakers.
- Graceful degradation.
- Database transaction safety.

### Performance
- Asynchronous request handling.
- Connection pooling.
- Efficient provider clients.
- Redis-based distributed rate limiting.
- Configurable timeouts.
- Controlled concurrency.

### Scalability
- Horizontal API scaling.
- Stateless gateway instances.
- Shared Redis state.
- Database connection management.
- Provider adapter independence.

### Cost Management
- Tenant budgets.
- Model pricing configuration.
- Token limits.
- Cost-aware routing.
- Request quotas.

Do not invent numerical SLOs. Propose initial targets, justify them, and request approval before treating them as contractual requirements.

---

# 5. HIGH-LEVEL ARCHITECTURE

Design the system around this request lifecycle:

CLIENT APPLICATION
       |
       v
FASTAPI GATEWAY
       |
       v
AUTHENTICATION
       |
       v
TENANT POLICY ENGINE
       |
       v
INPUT VALIDATION
       |
       v
INPUT GUARDRAILS
       |
       v
REQUEST CLASSIFICATION
       |
       v
HYBRID MODEL ROUTER
       |
       +------------------+
       |         |        |
       v         v        v
     OPENAI   GEMINI   ANTHROPIC
       |         |        |
       +---------+--------+
                 |
                 v
          OUTPUT GUARDRAILS
                 |
                 v
         RESPONSE VALIDATION
                 |
                 v
          USAGE ACCOUNTING
                 |
                 v
             RESPONSE

Supporting infrastructure:

POSTGRESQL:
- Tenants.
- API keys metadata.
- Policies.
- Provider configurations.
- Usage records.
- Audit records.

REDIS:
- Distributed rate limits.
- Temporary request state.
- Provider health state.
- Caching where safe.

OBSERVABILITY:
- OpenTelemetry.
- Prometheus metrics.
- Structured logs.
- Grafana dashboards.

---

# 6. MODULAR APPLICATION ARCHITECTURE

Start with a modular monolith.

Proposed structure:

app/
    api/
        v1/
        dependencies/

    core/
        config.py
        exceptions.py
        logging.py
        security.py

    auth/
        service.py
        api_keys.py
        dependencies.py

    tenants/
        models.py
        repository.py
        service.py

    policies/
        engine.py
        schemas.py
        repository.py

    guardrails/
        engine.py
        input.py
        output.py
        nemo/
        validators/

    routing/
        classifier.py
        router.py
        strategies/
        decision.py

    providers/
        base.py
        registry.py
        openai/
        gemini/
        anthropic/
        custom_openai/

    reliability/
        retry.py
        circuit_breaker.py
        failover.py
        timeout.py

    usage/
        token_tracking.py
        cost_calculator.py
        accounting.py

    rate_limiting/
        service.py
        redis_backend.py

    observability/
        metrics.py
        tracing.py
        audit.py

    database/
        models/
        repositories/
        session.py

    schemas/
        requests.py
        responses.py

tests/
    unit/
    integration/
    security/
    evaluation/
    load/

docs/
    architecture/
    adr/
    security/
    evaluation/
    operations/

The structure is a starting proposal, not a reason to create empty modules.

Implement components only when their responsibilities and interfaces are defined.

Enforce architectural boundaries using automated tests or import-linter contracts.

---

# 7. HYBRID ROUTING DESIGN

This is one of the most important components.

Implement routing as two distinct decision layers.

## Layer A: Deterministic Policy Routing

This layer enforces:

- Provider allowlists.
- Model allowlists.
- Budget restrictions.
- Context limits.
- Required capabilities.
- Tenant privacy restrictions.
- Provider availability.
- Request limits.

These decisions are mandatory.

## Layer B: Intelligent Classification

This layer estimates:

- Request category.
- Complexity.
- Required reasoning capability.
- Expected output format.
- Latency sensitivity.

Start with lightweight classification.

Evaluate whether a rules-based classifier is sufficient before adding another LLM call.

The classifier must not have authority to bypass Layer A.

## Routing Decision

The routing engine should produce a structured decision containing:

- Selected provider.
- Selected model.
- Request category.
- Routing strategy.
- Policy evaluation result.
- Selection reason.
- Fallback candidates.
- Estimated cost when pricing information exists.

Record routing decisions for evaluation.

Do not expose internal security rules or sensitive policy details to untrusted clients.

---

# 8. GUARDRAILS ENGINEERING

NeMo Guardrails is an integration component, not the entire security architecture.

Investigate its current APIs, supported Python versions, dependency compatibility, configuration format, and deployment requirements before selecting a version.

Implement:

1. Input validation.
2. Prompt injection detection.
3. Jailbreak detection.
4. Sensitive information policies.
5. Output validation.
6. Structured response validation.
7. Guardrail decision logging.
8. Fail-safe behavior.

Create a guardrail evaluation dataset.

Measure:

- True positives.
- False positives.
- False negatives.
- Precision.
- Recall.
- Detection latency.

Test malicious inputs, legitimate inputs, edge cases, and adversarial examples.

Do not claim protection against all prompt injection attacks.

---

# 9. DATABASE DESIGN

Propose a normalized PostgreSQL schema.

Potential entities:

- tenants
- api_keys
- tenant_policies
- provider_configs
- model_configs
- usage_records
- audit_events

Evaluate whether additional tables are justified.

Requirements:

- Secure API key metadata.
- Tenant-scoped queries.
- Appropriate indexes.
- Database migrations.
- Transaction boundaries.
- Data retention policies.

Evaluate PostgreSQL Row-Level Security where appropriate.

Never trust application-level tenant filters alone without assessing the consequences of an authorization bug.

Do not store plaintext API keys, passwords, or unnecessary sensitive prompt data.

---

# 10. API CONTRACTS

Document request and response schemas before implementation.

Example request:

POST /v1/chat/completions

{
  "model": "auto",
  "messages": [
    {
      "role": "user",
      "content": "Summarize this document."
    }
  ],
  "routing": {
    "strategy": "balanced"
  }
}

The example is illustrative.

Define:

- Supported parameters.
- Validation rules.
- Authentication requirements.
- Error codes.
- Provider-specific limitations.
- Streaming behavior.
- Timeout behavior.
- Usage response format.

Implement streaming only after its security, cancellation, accounting, and output-validation implications are designed.

Do not promise OpenAI compatibility without contract tests.

---

# 11. SECURITY THREAT MODEL

Create a threat model covering:

- API key theft.
- Cross-tenant data leakage.
- Prompt injection.
- Jailbreak attempts.
- Malicious model outputs.
- SSRF.
- Provider credential leakage.
- Denial of service.
- Rate-limit bypass.
- Cost exhaustion.
- Redis compromise.
- Database compromise.
- Log-based data leakage.
- Supply-chain vulnerabilities.

For each threat document:

- Threat description.
- Attack surface.
- Potential impact.
- Mitigation.
- Verification test.
- Residual risk.

Implement security tests before production-readiness claims.

---

# 12. OBSERVABILITY

Implement structured logging and metrics.

Important metrics:

Gateway:
- Total requests.
- Successful requests.
- Failed requests.
- Request latency.
- Active requests.

Routing:
- Provider selection count.
- Model selection count.
- Routing decision latency.
- Fallback frequency.

Guardrails:
- Rejection count.
- Detection latency.
- False-positive evaluation results.

Providers:
- Provider latency.
- Error rate.
- Timeout count.
- Retry count.
- Circuit breaker state.

Usage:
- Input tokens.
- Output tokens.
- Estimated cost.
- Cost per tenant.
- Cost per model.

Use request IDs and distributed trace IDs.

Never put API keys, authorization headers, or unredacted sensitive prompts into logs.

---

# 13. TESTING STRATEGY

Testing is mandatory.

## Unit Tests
- Authentication.
- Policy engine.
- Routing algorithm.
- Provider adapters.
- Guardrails.
- Cost calculation.
- Rate limiting.

## Integration Tests
- FastAPI and PostgreSQL.
- FastAPI and Redis.
- Provider adapter integration using mocked HTTP.
- NeMo Guardrails integration.
- Failover.
- Usage accounting.

## Security Tests
- Invalid API keys.
- Revoked API keys.
- Tenant isolation.
- Prompt injection.
- SSRF attempts.
- Rate-limit bypass.
- Cost exhaustion.
- Secret leakage.

## Contract Tests
- Request validation.
- Response compatibility.
- Provider error normalization.
- Streaming behavior if implemented.

## Load Tests

Evaluate:

- Requests per second.
- P50 latency.
- P95 latency.
- P99 latency.
- Error rate.
- CPU utilization.
- Memory consumption.
- Database connection usage.
- Redis latency.

Separate gateway processing latency from external provider inference latency.

Record test environment, concurrency, dataset, configuration, and limitations.

Never fabricate results.

---

# 14. BENCHMARKING AND EVALUATION

Compare at least three strategies:

A. Fixed model routing.

B. Deterministic rule-based routing.

C. Hybrid intelligent routing.

Evaluate:

- Task quality.
- Routing accuracy.
- Cost per request.
- Latency.
- Provider failure behavior.
- Guardrails detection quality.

Use representative test cases across different task categories.

Establish a baseline before claiming improvements.

The project must demonstrate measurable engineering value, not merely successful API calls.

---

# 15. DEPLOYMENT ARCHITECTURE

Initial development environment:

- Python.
- FastAPI.
- Docker.
- PostgreSQL.
- Redis.
- Pytest.
- GitHub Actions.

Initial hosting:

Render Free-tier for development and demonstration.

Possible deployment components:

- Render Web Service: FastAPI Gateway.
- Render PostgreSQL: Development database.
- Render Key Value: Temporary shared state/cache.

Important limitations:

- Free services may sleep.
- Free database has limited retention.
- Free Key Value has limited capacity and persistence.
- Background workers may require paid resources or an alternative execution strategy.

Do not design production reliability around free-tier guarantees.

Keep deployment configuration portable.

Production upgrades must be documented, not assumed.

No paid resource creation without explicit approval.

---

# 16. CI/CD

Implement GitHub Actions workflows for:

- Formatting.
- Linting.
- Type checking.
- Unit tests.
- Integration tests.
- Security scanning.
- Dependency checks.
- Docker build.
- Architectural boundary checks.

Use branch protection recommendations.

Deployment must happen only after required checks pass.

Never place cloud secrets in repository files.

---

# 17. PHASED IMPLEMENTATION PLAN

Execute the project in these phases.

## PHASE 0 — DISCOVERY AND ARCHITECTURE

Do not write application code.

Tasks:

1. Inspect the repository.
2. Identify available runtime and Python versions.
3. Investigate NeMo Guardrails compatibility.
4. Define business requirements.
5. Define functional requirements.
6. Define non-functional requirements.
7. Create HLD.
8. Create LLD.
9. Define routing algorithm.
10. Define provider abstraction.
11. Create database design.
12. Create API contracts.
13. Create threat model.
14. Create evaluation plan.
15. Create deployment architecture.
16. Document trade-offs.
17. Create acceptance criteria.

Deliverables:

- PRD.md
- HLD.md
- LLD.md
- SECURITY.md
- EVALUATION.md
- DEPLOYMENT.md
- API_SPEC.md
- AGENTS.md
- ADR directory
- PHASE_PLAN.md

Stop and request human approval.

## PHASE 1 — PROJECT FOUNDATION

After approval:

- Initialize project.
- Configure dependencies.
- Create modular structure.
- Configure environment management.
- Configure Docker.
- Configure database migrations.
- Set up linting and type checking.
- Configure initial CI.
- Add foundational tests.

Acceptance: clean build, passing tests, validated architecture boundaries.

## PHASE 2 — GATEWAY CORE

Implement:

- FastAPI application.
- Request and response schemas.
- Authentication.
- Tenant identification.
- Policy enforcement.
- Error handling.
- Health and readiness endpoints.

Acceptance: authenticated requests and tenant policy enforcement work correctly.

## PHASE 3 — GUARDRAILS ENGINE

Implement:

- NeMo integration.
- Input validators.
- Output validators.
- Guardrail policies.
- Security test dataset.
- Evaluation scripts.

Acceptance: guardrails work with tested legitimate and malicious inputs.

## PHASE 4 — INTELLIGENT ROUTER

Implement:

- Deterministic baseline.
- Task classification.
- Routing policies.
- Model capability registry.
- Cost-aware routing.
- Latency-aware routing.

Acceptance: routing decisions are explainable, reproducible, and policy-compliant.

## PHASE 5 — PROVIDER INTEGRATION

Implement:

- OpenAI adapter.
- Gemini adapter.
- Anthropic adapter.
- Custom OpenAI-compatible adapter.
- Normalized errors.
- Timeout handling.

Acceptance: provider contract tests pass.

## PHASE 6 — RELIABILITY AND OBSERVABILITY

Implement:

- Retry policies.
- Circuit breaker.
- Failover.
- Redis rate limiting.
- Usage accounting.
- Cost tracking.
- Metrics.
- Tracing.
- Audit logging.

Acceptance: failure scenarios are tested and observable.

## PHASE 7 — VALIDATION AND DEPLOYMENT

Implement:

- Full integration tests.
- Security tests.
- Load tests.
- Routing benchmarks.
- Guardrails evaluation.
- Docker deployment.
- Render deployment.
- Operational documentation.

Produce a production-readiness report.

Do not declare production-ready if critical security, reliability, or performance requirements remain unmet.

---

# 18. ARCHITECTURE DECISIONS AND TRADE-OFFS

For every significant technology choice, compare alternatives.

Examples:

- FastAPI vs Django.
- NeMo Guardrails vs custom validation.
- PostgreSQL vs dedicated vector/database infrastructure.
- Redis vs database-backed rate limiting.
- Rule-based vs LLM-based classification.
- Single gateway vs microservices.
- Synchronous vs asynchronous execution.

Document:

- Selected option.
- Alternatives.
- Reasons.
- Cost.
- Complexity.
- Security implications.
- Reliability implications.
- Operational burden.
- Future migration path.

Do not select a technology simply because it is popular.

---

# 19. REQUIRED AGENT WORKFLOW

You must work incrementally.

At the beginning of each phase:

1. Explain the objective.
2. Identify dependencies.
3. Explain architectural decisions.
4. Define acceptance criteria.
5. List expected files.

During implementation:

1. Work on one logical module at a time.
2. Explain important code changes.
3. Run relevant tests.
4. Report failures honestly.
5. Do not hide technical debt.
6. Avoid unrelated refactoring.

At the end of each phase:

1. Summarize completed work.
2. List modified files.
3. Report tests and actual results.
4. Report known limitations.
5. Explain remaining risks.
6. Request approval before proceeding.

Do not automatically continue into another major phase without approval.

---

# 20. FIRST EXECUTION INSTRUCTION

START WITH PHASE 0 ONLY.

Your immediate task is:

1. Inspect the existing repository and environment.
2. Determine whether a project already exists.
3. Check Python version and available dependencies.
4. Research the current official NVIDIA NeMo Guardrails documentation and compatibility requirements.
5. Evaluate the proposed architecture.
6. Identify missing requirements and potential risks.
7. Produce the complete Phase 0 documentation.
8. Create an initial AGENTS.md with project-specific engineering rules.
9. Provide an architecture diagram.
10. Present architecture alternatives and trade-offs.
11. Present an implementation roadmap with acceptance criteria.

DO NOT:

- Implement FastAPI endpoints.
- Install unnecessary dependencies.
- Create paid cloud resources.
- Deploy anything.
- Create real provider API keys.
- Commit secrets.
- Start Phase 1.
- Fabricate benchmark results.

Wait for explicit human approval.

## FINAL OBJECTIVE

Deliver a secure, reliable, observable, cost-aware, multi-provider AI infrastructure gateway.

The final platform should allow multiple applications to consume different LLM providers through one consistent API while maintaining centralized routing, security, policy enforcement, cost control, and observability.

Build a real engineering solution that can be extended and operated in production.
