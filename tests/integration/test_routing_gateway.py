"""Phase 4 integration tests: hybrid router wired into chat completions.

Verifies the gateway block reflects the real routing decision, the
decision log (audit ``routing`` rows) contains codes/estimates only,
policy denials happen before routing, unknown models 404 with zero
provider calls, and identical requests replay identical decisions.
"""

import asyncio
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.database import models  # noqa: F401  (register tables on Base.metadata)
from app.database.base import Base
from app.database.repositories import (
    ApiKeyRepository,
    TenantPolicyRepository,
    TenantRepository,
)
from app.database.session import create_session_factory
from app.main import create_app
from app.providers.base import ProviderRequest, ProviderResponse
from app.providers.stub import StubProviderAdapter
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

PEPPER = "phase4-integration-pepper"
ALL_SCOPES = ["chat:completions", "models:read", "usage:read"]


class RecordingStub(StubProviderAdapter):
    """Stub provider that records every chat invocation."""

    def __init__(self) -> None:
        self.calls = 0
        self.requests: list[ProviderRequest] = []

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        self.requests.append(request)
        return await super().generate(request)


async def _seed(url: str) -> dict[str, str]:
    engine = create_async_engine(url)
    factory = create_session_factory(engine)
    keys: dict[str, str] = {}
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            tenants = TenantRepository()
            policies = TenantPolicyRepository()
            api_keys = ApiKeyRepository()

            main_tenant = await tenants.create(session, "tenant-route")
            await policies.create(
                session,
                tenant_id=main_tenant.id,
                allowed_providers=["stub"],
                request_rate_limit={"window_s": 60, "max_requests": 120},
            )
            restricted = await tenants.create(session, "tenant-restricted")
            await policies.create(
                session,
                tenant_id=restricted.id,
                allowed_providers=["stub"],
                allowed_models=["other-model"],
                request_rate_limit={"window_s": 60, "max_requests": 120},
            )

            async def make_key(label: str, tenant_id: Any) -> None:
                raw, prefix = generate_api_key()
                await api_keys.create(
                    session,
                    tenant_id=tenant_id,
                    key_prefix=prefix,
                    key_hash=hash_api_key(raw, PEPPER),
                    scopes=ALL_SCOPES,
                )
                keys[label] = raw

            await make_key("main", main_tenant.id)
            await make_key("restricted", restricted.id)
            await session.commit()
    finally:
        await engine.dispose()
    return keys


@pytest.fixture()
def gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    for key in ("DATABASE_URL", "REDIS_URL", "GWG_API_KEY_PEPPER"):
        monkeypatch.delenv(key, raising=False)
    db_path = tmp_path / "gwg-phase4.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    keys = asyncio.run(_seed(url))

    settings = Settings()
    settings.database_url = url
    settings.api_key_pepper = PEPPER
    app = create_app(settings)
    recording = RecordingStub()
    app.state.provider_registry.register(recording)
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client, keys=keys, recording=recording, db_path=db_path
        )


def headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def chat(client: TestClient, key: str, content: str, **overrides: Any) -> Any:
    payload: dict[str, Any] = {
        "model": "auto",
        "messages": [{"role": "user", "content": content}],
    }
    payload.update(overrides)
    return client.post("/v1/chat/completions", json=payload, headers=headers(key))


def audit_rows(db_path: Path, event_type: str) -> list[dict[str, Any]]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT outcome, metadata FROM audit_events WHERE event_type = ? "
            "ORDER BY rowid",
            (event_type,),
        ).fetchall()
    finally:
        connection.close()
    parsed: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["metadata"] = json.loads(item["metadata"] or "{}")
        parsed.append(item)
    return parsed


def test_auto_routing_decision_in_gateway_block_and_log(
    gateway: SimpleNamespace,
) -> None:
    text = "Write a Python function to sort a list of numbers"
    response = chat(gateway.client, gateway.keys["main"], text)
    assert response.status_code == 200, response.text
    body = response.json()
    routing_block = body["gateway"]["routing"]
    assert routing_block["strategy"] == "balanced"
    assert routing_block["category"] == "coding"
    assert routing_block["fallback_candidates"] == []
    assert "selected=stub-1" in routing_block["reason"]
    assert body["model"] == "stub-1"
    assert gateway.recording.calls == 1

    events = [
        e for e in audit_rows(gateway.db_path, "routing") if e["outcome"] == "selected"
    ]
    assert len(events) == 1
    metadata = events[0]["metadata"]
    assert metadata["selected_model"] == "stub-1"
    assert metadata["selected_provider"] == "stub"
    assert metadata["category"] == "coding"
    assert metadata["survivor_count"] == 1
    # Decision log carries codes/estimates only — never the raw prompt.
    assert text not in json.dumps(metadata)


def test_fixed_strategy_explicit_model(gateway: SimpleNamespace) -> None:
    response = chat(
        gateway.client,
        gateway.keys["main"],
        "Habari yako",
        model="stub-1",
        routing={"strategy": "fixed"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["gateway"]["routing"]["strategy"] == "fixed"
    assert "explicit=stub-1" in body["gateway"]["routing"]["reason"]


def test_unknown_model_404_after_routing_audit(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["main"], "Hello", model="gpt-unknown")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "model_not_found"
    assert gateway.recording.calls == 0
    events = audit_rows(gateway.db_path, "routing")
    assert events[-1]["outcome"] == "unknown_model"
    assert events[-1]["metadata"]["requested_model"] == "gpt-unknown"


def test_policy_denial_precedes_routing(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["restricted"], "Hello", model="stub-1")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_policy_denied"
    assert gateway.recording.calls == 0
    # Policy denied first: routing never ran, so no routing rows at all.
    assert audit_rows(gateway.db_path, "routing") == []


def test_identical_requests_replay_identical_decisions(
    gateway: SimpleNamespace,
) -> None:
    text = "Summarize this report and compare the pros and cons"
    first = chat(gateway.client, gateway.keys["main"], text)
    second = chat(gateway.client, gateway.keys["main"], text)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["gateway"]["routing"] == second.json()["gateway"]["routing"]
    events = [
        e for e in audit_rows(gateway.db_path, "routing") if e["outcome"] == "selected"
    ]
    assert len(events) == 2
    assert events[0]["metadata"] == events[1]["metadata"]


def test_context_window_no_candidate_503(gateway: SimpleNamespace) -> None:
    # ~7500 chars stays under the guardrail limit but, with max_tokens,
    # exceeds the stub catalog context window (4096) at Layer A.
    response = chat(
        gateway.client,
        gateway.keys["main"],
        "word " * 1500,
        max_tokens=3000,
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert gateway.recording.calls == 0
    events = audit_rows(gateway.db_path, "routing")
    assert events[-1]["outcome"] == "no_candidate"
    assert "context_window_too_small" in events[-1]["metadata"]["codes"]


def test_structured_output_routing_signal(gateway: SimpleNamespace) -> None:
    response = chat(
        gateway.client,
        gateway.keys["main"],
        "Give me the user as JSON",
        response_format={"type": "json_object"},
    )
    assert response.status_code == 200, response.text
    events = [
        e for e in audit_rows(gateway.db_path, "routing") if e["outcome"] == "selected"
    ]
    assert "structured_output" in events[-1]["metadata"]["signals"]
