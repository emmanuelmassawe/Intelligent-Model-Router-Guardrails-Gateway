"""Phase 6 integration tests: reliability, rate limiting, usage, metrics.

Stub-only gateway (no provider env). Verifies: idempotent usage
accounting + tenant-scoped listing/pagination, request-rate limiting
(429), spend/token-budget denials fed by PostgreSQL aggregates,
circuit-open exclusion at routing Layer A, and the /metrics surface.
"""

import asyncio
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.database import models  # noqa: F401  (register tables on Base.metadata)
from app.database.base import Base
from app.database.repositories import (
    ApiKeyRepository,
    TenantPolicyRepository,
    TenantRepository,
    UsageRepository,
)
from app.database.session import create_session_factory
from app.main import create_app
from app.usage.service import UsageService
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

PEPPER = "phase6-integration-pepper"
ALL_SCOPES = ["chat:completions", "models:read", "usage:read"]


async def _seed(url: str) -> dict[str, Any]:
    engine = create_async_engine(url)
    factory = create_session_factory(engine)
    keys: dict[str, str] = {}
    tenant_ids: dict[str, UUID] = {}
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            tenants = TenantRepository()
            policies = TenantPolicyRepository()
            api_keys = ApiKeyRepository()
            usage = UsageRepository()

            def stub_policy(name: str, **overrides: Any) -> Any:
                return policies.create(
                    session,
                    tenant_id=tenant_ids[name],
                    allowed_providers=["stub"],
                    request_rate_limit={"window_s": 60, "max_requests": 120},
                    **overrides,
                )

            for name in ("main", "limited", "spend", "token", "other"):
                tenant = await tenants.create(session, name)
                tenant_ids[name] = tenant.id

            await stub_policy("main")
            await policies.create(
                session,
                tenant_id=tenant_ids["limited"],
                allowed_providers=["stub"],
                request_rate_limit={"window_s": 60, "max_requests": 2},
            )
            await stub_policy("spend", monthly_spend_limit=Decimal("0.01"))
            await stub_policy(
                "token", token_budget={"period": "monthly", "max_tokens": 5}
            )
            await stub_policy("other")

            async def make_key(
                label: str, tenant_name: str, scopes: list[str] = ALL_SCOPES
            ) -> None:
                raw, prefix = generate_api_key()
                await api_keys.create(
                    session,
                    tenant_id=tenant_ids[tenant_name],
                    key_prefix=prefix,
                    key_hash=hash_api_key(raw, PEPPER),
                    scopes=scopes,
                )
                keys[label] = raw

            await make_key("main", "main")
            await make_key("main_noscope", "main", scopes=["chat:completions"])
            await make_key("limited", "limited")
            await make_key("spend", "spend")
            await make_key("token", "token")
            await make_key("other", "other")

            # Pre-seeded spend/token usage for the budget tenants.
            await usage.create_idempotent(
                session,
                tenant_id=tenant_ids["spend"],
                api_key_id=None,
                request_id="seed-spend-1",
                provider="stub",
                model="stub-1",
                prompt_tokens=10,
                completion_tokens=10,
                estimated_cost_usd=Decimal("1.00"),
                pricing_version="test",
                latency_ms=1.0,
                status="success",
            )
            await usage.create_idempotent(
                session,
                tenant_id=tenant_ids["token"],
                api_key_id=None,
                request_id="seed-token-1",
                provider="stub",
                model="stub-1",
                prompt_tokens=60,
                completion_tokens=40,
                estimated_cost_usd=Decimal("0"),
                pricing_version="test",
                latency_ms=1.0,
                status="success",
            )
            await session.commit()
    finally:
        await engine.dispose()
    return {"keys": keys, "tenant_ids": tenant_ids, "url": url}


@pytest.fixture()
def gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    for key in (
        "DATABASE_URL",
        "REDIS_URL",
        "GWG_API_KEY_PEPPER",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    db_path = tmp_path / "gwg-phase6.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    seeded = asyncio.run(_seed(url))

    settings = Settings()
    settings.database_url = url
    settings.api_key_pepper = PEPPER
    app = create_app(settings)
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            keys=seeded["keys"],
            tenant_ids=seeded["tenant_ids"],
            url=url,
            app=app,
        )


def headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def chat(client: TestClient, key: str, content: str = "Say hello") -> Any:
    return client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": content}]},
        headers=headers(key),
    )


def list_usage(client: TestClient, key: str, **params: Any) -> Any:
    return client.get("/v1/usage", params=params, headers=headers(key))


def test_chat_records_usage_and_lists(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["main"])
    assert response.status_code == 200, response.text

    listing = list_usage(gateway.client, gateway.keys["main"])
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert len(body["data"]) == 1
    row = body["data"][0]
    assert row["provider"] == "stub"
    assert row["model"] == "stub-1"
    assert row["total_tokens"] >= 1
    assert row["cost_estimate"] is True
    assert row["status"] == "success"
    assert body["next_cursor"] is None


def test_usage_is_tenant_scoped(gateway: SimpleNamespace) -> None:
    assert chat(gateway.client, gateway.keys["main"]).status_code == 200
    listing = list_usage(gateway.client, gateway.keys["other"])
    assert listing.status_code == 200
    assert listing.json()["data"] == []


def test_usage_pagination_and_filters(gateway: SimpleNamespace) -> None:
    for _ in range(3):
        assert chat(gateway.client, gateway.keys["main"]).status_code == 200

    page1 = list_usage(gateway.client, gateway.keys["main"], limit=2).json()
    assert len(page1["data"]) == 2
    assert page1["next_cursor"]

    page2 = list_usage(
        gateway.client, gateway.keys["main"], limit=2, cursor=page1["next_cursor"]
    ).json()
    assert len(page2["data"]) == 1
    assert page2["next_cursor"] is None
    ids1 = {r["request_id"] for r in page1["data"]}
    ids2 = {r["request_id"] for r in page2["data"]}
    assert not (ids1 & ids2)

    future = list_usage(
        gateway.client, gateway.keys["main"], **{"from": "2999-01-01T00:00:00Z"}
    )
    assert future.json()["data"] == []


def test_usage_requires_scope(gateway: SimpleNamespace) -> None:
    response = list_usage(gateway.client, gateway.keys["main_noscope"])
    assert response.status_code == 403


def test_rate_limit_rejects_beyond_window(gateway: SimpleNamespace) -> None:
    assert chat(gateway.client, gateway.keys["limited"]).status_code == 200
    assert chat(gateway.client, gateway.keys["limited"]).status_code == 200
    third = chat(gateway.client, gateway.keys["limited"])
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "rate_limit_exceeded"


def test_spend_cap_denies_from_usage_aggregates(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["spend"])
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_policy_denied"
    # No new usage was recorded: the denial happened before any provider call.
    listing = list_usage(gateway.client, gateway.keys["spend"]).json()
    assert [r["request_id"] for r in listing["data"]] == ["seed-spend-1"]


def test_token_budget_denies_from_usage_aggregates(gateway: SimpleNamespace) -> None:
    response = chat(gateway.client, gateway.keys["token"])
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_policy_denied"


def test_circuit_open_excludes_provider(gateway: SimpleNamespace) -> None:
    assert chat(gateway.client, gateway.keys["main"]).status_code == 200
    breaker = gateway.app.state.reliability.circuits.for_provider("stub")
    for _ in range(3):
        breaker.record_failure()
    response = chat(gateway.client, gateway.keys["main"])
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"

    metrics = gateway.client.get("/metrics")
    assert 'circuit_state{provider="stub"} 1' in metrics.text


def test_metrics_endpoint_shape(gateway: SimpleNamespace) -> None:
    assert chat(gateway.client, gateway.keys["main"]).status_code == 200
    metrics = gateway.client.get("/metrics")
    assert metrics.status_code == 200
    assert "gateway_requests_total" in metrics.text
    assert 'outcome="success"' in metrics.text
    assert "usage_tokens_total" in metrics.text


async def _record_twice(url: str, tenant_id: UUID) -> tuple[int, int]:
    engine = create_async_engine(url)
    factory = create_session_factory(engine)
    service = UsageService()
    try:
        async with factory() as session:
            first = await service.record(
                session,
                tenant_id=tenant_id,
                api_key_id=None,
                request_id="idem-req-1",
                provider="stub",
                model="stub-1",
                prompt_tokens=3,
                completion_tokens=2,
                estimated_cost_usd=Decimal("0.001"),
                pricing_version="test",
                latency_ms=1.0,
                status="success",
            )
            await session.commit()
            second = await service.record(
                session,
                tenant_id=tenant_id,
                api_key_id=None,
                request_id="idem-req-1",
                provider="stub",
                model="stub-1",
                prompt_tokens=3,
                completion_tokens=2,
                estimated_cost_usd=Decimal("0.001"),
                pricing_version="test",
                latency_ms=1.0,
                status="success",
            )
            await session.commit()
            rows = await service.list_for_tenant(session, tenant_id)
            count = sum(1 for r in rows if r.request_id == "idem-req-1")
            return (
                (1 if first is not None else 0, count) if second is None else (2, count)
            )
    finally:
        await engine.dispose()


def test_usage_recording_is_idempotent(gateway: SimpleNamespace) -> None:
    recorded, count = asyncio.run(
        _record_twice(gateway.url, gateway.tenant_ids["main"])
    )
    assert recorded == 1
    assert count == 1
