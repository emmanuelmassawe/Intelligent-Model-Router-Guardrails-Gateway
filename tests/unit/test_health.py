"""Phase 2/3 probes: /health open; /ready fails closed without a database."""

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def make_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for key in ("DATABASE_URL", "REDIS_URL", "GWG_API_KEY_PEPPER"):
        monkeypatch.delenv(key, raising=False)
    return TestClient(create_app(Settings()))


def test_health_endpoint_responds_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(monkeypatch) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "intelligent-model-router-gateway"
    assert body["version"] == "0.1.0"


def test_ready_fails_closed_without_database(monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(monkeypatch) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "not_configured"
    # Phase 3: NeMo is built from configs/nemo at startup; the check
    # reflects its build state instead of the Phase 2 placeholder.
    assert body["checks"]["nemo"] in {"ok", "error", "disabled"}
    assert "nemo_not_implemented" not in body["warnings"]
    assert "redis_not_configured" in body["warnings"]


def test_ready_reports_guardrails_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DATABASE_URL", "REDIS_URL", "GWG_API_KEY_PEPPER"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings()
    settings.guardrails_enabled = False
    with TestClient(create_app(settings)) as client:
        response = client.get("/ready")
    assert response.status_code == 503  # still no database
    body = response.json()
    assert body["checks"]["nemo"] == "disabled"
    assert "nemo_disabled" in body["warnings"]
