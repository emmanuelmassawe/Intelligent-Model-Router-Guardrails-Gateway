"""app.observability — metrics registry + dashboards as code (Phase 6).

Families follow HLD §9 (gateway, routing, guardrails, provider,
circuit, usage). Labels come only from fixed vocabularies — never from
prompts, tenants' content, or secrets. ``GET /metrics`` renders the
registry in Prometheus text format.
"""

from app.observability.metrics import MetricsRegistry

__all__ = ["MetricsRegistry"]
