"""Phase 2 acceptance tests (PHASE_PLAN.md Phase 2, SECURITY.md T01/T02).

Runs the real FastAPI app against a disposable SQLite database seeded via
the repositories, with a recording stub provider proving that denied
requests never reach a provider (call count stays 0).
"""

import asyncio
import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.database import models  # noqa: F401  (register tables on Base.metadata)
from app.database.base import Base
from app.database.models import ApiKey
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
from httpx import Response
from sqlalchemy.ext.asyncio import create_async_engine

PEPPER = "integration-test-pepper-do-not-use-in-prod"
ALL_SCOPES = ["chat:completions", "models:read", "usage:read"]


class RecordingStub(StubProviderAdapter):
    """Stub provider that records every invocation."""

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

            def policy_kwargs(**overrides: Any) -> dict[str, Any]:
                base: dict[str, Any] = {
                    "request_rate_limit": {"window_s": 60, "max_requests": 120}
                }
                base.update(overrides)
                return base

            tenant_a = await tenants.create(session, "tenant-a")
            tenant_b = await tenants.create(session, "tenant-b")
            tenant_c = await tenants.create(session, "tenant-c")
            tenant_d = await tenants.create(session, "tenant-d")
            tenant_e = await tenants.create(session, "tenant-e")

            await policies.create(
                session,
                tenant_id=tenant_a.id,
                allowed_providers=["stub"],
                **policy_kwargs(),
            )
            await policies.create(
                session, tenant_id=tenant_b.id, allowed_providers=[], **policy_kwargs()
            )
            await policies.create(
                session,
                tenant_id=tenant_c.id,
                allowed_providers=["stub"],
                allowed_models=["other-model"],
                **policy_kwargs(),
            )
            await policies.create(
                session,
                tenant_id=tenant_d.id,
                allowed_providers=["stub"],
                max_request_bytes=10,
                **policy_kwargs(),
            )
            await policies.create(
                session,
                tenant_id=tenant_e.id,
                allowed_providers=["stub"],
                max_context_tokens=1,
                **policy_kwargs(),
            )

            async def make_key(
                label: str, tenant_id: UUID, scopes: list[str]
            ) -> ApiKey:
                raw, prefix = generate_api_key()
                row = await api_keys.create(
                    session,
                    tenant_id=tenant_id,
                    key_prefix=prefix,
                    key_hash=hash_api_key(raw, PEPPER),
                    scopes=scopes,
                )
                keys[label] = raw
                return row

            await make_key("a", tenant_a.id, ALL_SCOPES)
            revoked = await make_key("a_revoked", tenant_a.id, ALL_SCOPES)
            revoked.status = "revoked"
            revoked.revoked_at = datetime.now(UTC)
            expired = await make_key("a_expired", tenant_a.id, ALL_SCOPES)
            expired.expires_at = datetime.now(UTC) - timedelta(days=1)
            await make_key("a_limited", tenant_a.id, ["models:read"])
            await make_key("b", tenant_b.id, ALL_SCOPES)
            await make_key("c", tenant_c.id, ALL_SCOPES)
            await make_key("d", tenant_d.id, ALL_SCOPES)
            await make_key("e", tenant_e.id, ALL_SCOPES)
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
    db_path = tmp_path / "gwg-test.db"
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
            client=client, keys=keys, recording=recording, db_path=db_path, url=url
        )


def headers(key: str, **extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", **extra}


def chat(client: TestClient, key: str, **payload_overrides: object) -> Response:
    payload: dict[str, object] = {
        "model": "auto",
        "messages": [{"role": "user", "content": "Hello gateway"}],
    }
    payload.update(payload_overrides)
    response: Response = client.post(
        "/v1/chat/completions", json=payload, headers=headers(key)
    )
    return response


def db_query(
    db_path: Path, sql: str, params: tuple[object, ...] = ()
) -> list[dict[str, Any]]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def audit_rows(db_path: Path, event_type: str) -> list[dict[str, Any]]:
    rows = db_query(
        db_path,
        "SELECT tenant_id, actor, outcome, metadata FROM audit_events "
        "WHERE event_type = ? ORDER BY rowid",
        (event_type,),
    )
    for row in rows:
        row["metadata"] = json.loads(row["metadata"] or "{}")
    return rows


# --- Happy path -------------------------------------------------------------


def test_valid_key_chat_succeeds(gateway: SimpleNamespace) -> None:
    response = gateway.client.post(
        "/v1/chat/completions",
        json={
            "model": "auto",
            "messages": [{"role": "user", "content": "Hello gateway"}],
        },
        headers=headers(gateway.keys["a"], **{"X-Request-Id": "req_test_1"}),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "stub"
    assert body["model"] == "stub-1"
    assert body["choices"][0]["message"]["content"].startswith(
        "Stub response: Hello gateway"
    )
    assert body["usage"]["prompt_tokens"] > 0
    assert body["usage"]["total_tokens"] == (
        body["usage"]["prompt_tokens"] + body["usage"]["completion_tokens"]
    )
    assert body["gateway"]["request_id"] == "req_test_1"
    assert response.headers["x-request-id"] == "req_test_1"
    assert gateway.recording.calls == 1


def test_ready_ok_with_database(gateway: SimpleNamespace) -> None:
    response = gateway.client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["checks"]["database"] == "ok"
    assert "redis_not_configured" in body["warnings"]


# --- Authentication failures (401 + audit) ----------------------------------


def test_missing_key_401(gateway: SimpleNamespace) -> None:
    response = gateway.client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"
    events = [
        e for e in audit_rows(gateway.db_path, "auth") if e["outcome"] == "failure"
    ]
    assert any(e["metadata"].get("reason") == "missing_credentials" for e in events)


def test_wrong_key_401_and_audit(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, "gwg_wrong-wrong-wrong-key")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_api_key"
    assert gateway.recording.calls == 0
    events = audit_rows(gateway.db_path, "auth")
    assert any(
        e["outcome"] == "failure" and e["metadata"].get("reason") == "invalid_api_key"
        for e in events
    )


def test_revoked_key_401(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a_revoked"])
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "api_key_revoked"
    assert gateway.recording.calls == 0


def test_expired_key_401(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a_expired"])
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_api_key"
    assert gateway.recording.calls == 0


def test_insufficient_scope_403_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a_limited"])
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_scope"
    assert gateway.recording.calls == 0


# --- Policy denials before any provider call --------------------------------


def test_policy_no_providers_denied_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["b"])
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_policy_denied"
    assert gateway.recording.calls == 0
    denied = [
        e for e in audit_rows(gateway.db_path, "policy") if e["outcome"] == "denied"
    ]
    assert denied and "no_allowed_providers" in denied[-1]["metadata"]["violated_rules"]


def test_policy_model_not_allowed_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["c"], model="stub-1")
    assert response.status_code == 403
    assert gateway.recording.calls == 0
    denied = [
        e for e in audit_rows(gateway.db_path, "policy") if e["outcome"] == "denied"
    ]
    assert "model_not_allowed" in denied[-1]["metadata"]["violated_rules"]


def test_policy_size_limit_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["d"])
    assert response.status_code == 403
    assert gateway.recording.calls == 0
    denied = [
        e for e in audit_rows(gateway.db_path, "policy") if e["outcome"] == "denied"
    ]
    assert "request_too_large" in denied[-1]["metadata"]["violated_rules"]


def test_policy_context_limit_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["e"])
    assert response.status_code == 403
    assert gateway.recording.calls == 0
    denied = [
        e for e in audit_rows(gateway.db_path, "policy") if e["outcome"] == "denied"
    ]
    assert "context_too_large" in denied[-1]["metadata"]["violated_rules"]


def test_unknown_model_404_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a"], model="gpt-unknown")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "model_not_found"
    assert gateway.recording.calls == 0


def test_stream_rejected_400_before_provider(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a"], stream=True)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert gateway.recording.calls == 0


def test_empty_messages_400(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["a"], messages=[])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert gateway.recording.calls == 0


# --- Tenant isolation --------------------------------------------------------


def test_models_endpoint_is_tenant_filtered(gateway: SimpleNamespace) -> None:
    response_a = gateway.client.get("/v1/models", headers=headers(gateway.keys["a"]))
    assert [m["id"] for m in response_a.json()["data"]] == ["stub-1"]

    response_b = gateway.client.get("/v1/models", headers=headers(gateway.keys["b"]))
    assert response_b.json()["data"] == []


def test_repository_layer_is_tenant_scoped(gateway: SimpleNamespace) -> None:
    async def check() -> tuple[set[str], set[str]]:
        engine = create_async_engine(gateway.url)
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                a_keys = await ApiKeyRepository().list_by_tenant(
                    session, _tenant_id(gateway.db_path, "tenant-a")
                )
                b_keys = await ApiKeyRepository().list_by_tenant(
                    session, _tenant_id(gateway.db_path, "tenant-b")
                )
                return (
                    {str(k.id) for k in a_keys},
                    {str(k.id) for k in b_keys},
                )
        finally:
            await engine.dispose()

    a_ids, b_ids = asyncio.run(check())
    assert len(a_ids) == 4  # main, revoked, expired, limited
    assert len(b_ids) == 1
    assert a_ids.isdisjoint(b_ids)


def _tenant_id(db_path: Path, name: str) -> UUID:
    rows = db_query(db_path, "SELECT id FROM tenants WHERE name = ?", (name,))

    return UUID(rows[0]["id"])


def test_no_plaintext_key_stored_or_audited(gateway: SimpleNamespace) -> None:
    rows = db_query(gateway.db_path, "SELECT key_prefix, key_hash FROM api_keys")
    raw_a = gateway.keys["a"]
    for row in rows:
        assert row["key_hash"] != raw_a
        assert raw_a not in row["key_prefix"] + row["key_hash"]

    assert raw_a not in json.dumps(audit_rows(gateway.db_path, "auth"))
    assert raw_a not in json.dumps(audit_rows(gateway.db_path, "policy"))
