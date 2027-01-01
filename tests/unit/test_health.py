"""Phase 1 smoke tests: /health responds; /ready is an honest skeleton 503."""

from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def make_client() -> TestClient:
    return TestClient(create_app(Settings()))


def test_health_endpoint_responds_ok() -> None:
    with make_client() as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "intelligent-model-router-gateway"
    assert body["version"] == "0.1.0"


def test_ready_endpoint_is_honest_skeleton_until_phase_2() -> None:
    with make_client() as client:
        response = client.get("/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "not_configured"
    assert body["checks"]["redis"] == "not_configured"
    assert body["checks"]["nemo"] == "not_configured"
