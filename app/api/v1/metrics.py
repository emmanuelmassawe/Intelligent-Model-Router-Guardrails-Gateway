"""GET /metrics — Prometheus text exposure of the registry (API_SPEC §3.4).

Unauthenticated by design (scrapers have no tenant key); real
deployments must network-restrict this path (DEPLOYMENT.md §7). The
payload contains only fixed-vocabulary labels — never prompts, tenant
content, or secrets.
"""

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from app.observability.metrics import MetricsRegistry
from app.reliability.failover import ReliabilityService

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(request: Request) -> str:
    """Render the in-process metrics registry (Prometheus text format)."""
    registry = cast(MetricsRegistry, request.app.state.metrics)
    reliability = cast(ReliabilityService, request.app.state.reliability)
    return registry.render(reliability.circuits.snapshot())
