"""Phase 5 integration tests: real-provider adapters behind the gateway.

Settings enable the OpenAI adapter with a fake key, so the routing
catalog includes gpt-4o-mini; the registry adapter is then swapped for
a fake-transport clone (no network, no real keys). Verifies routing to
the real provider, normalized upstream errors, policy-before-provider,
and SSRF rejection of client-supplied URLs (T06).
"""

import asyncio
import json
from collections.abc import Iterator, Mapping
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
from app.providers.openai_compatible import OpenAIAdapter
from app.providers.transport import HttpResponseData
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

PEPPER = "phase5-integration-pepper"
ALL_SCOPES = ["chat:completions", "models:read", "usage:read"]
FAKE_KEY = "sk-test-fake-key-do-not-use-in-prod"


class FakeTransport:
    """Canned upstream: records calls, returns queued responses."""

    def __init__(self, response: HttpResponseData) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any],
        timeout_seconds: float,
    ) -> HttpResponseData:
        self.calls.append(
            {"url": url, "headers": dict(headers), "payload": dict(payload)}
        )
        return self.response


def upstream_ok(content: str = "Hello from gpt-4o-mini") -> HttpResponseData:
    body = {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 4},
    }
    return HttpResponseData(status=200, headers={}, text=json.dumps(body))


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

            openai_tenant = await tenants.create(session, "tenant-openai")
            await policies.create(
                session,
                tenant_id=openai_tenant.id,
                allowed_providers=["openai"],
                allowed_models=["gpt-4o-mini"],
                request_rate_limit={"window_s": 60, "max_requests": 120},
            )
            stub_tenant = await tenants.create(session, "tenant-stubonly")
            await policies.create(
                session,
                tenant_id=stub_tenant.id,
                allowed_providers=["stub"],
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

            await make_key("openai", openai_tenant.id)
            await make_key("stub", stub_tenant.id)
            await session.commit()
    finally:
        await engine.dispose()
    return keys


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
    db_path = tmp_path / "gwg-phase5.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    keys = asyncio.run(_seed(url))

    settings = Settings()
    settings.database_url = url
    settings.api_key_pepper = PEPPER
    settings.openai_api_key = (
        FAKE_KEY  # enables catalog + adapter (fake transport swapped in)
    )
    app = create_app(settings)
    transport = FakeTransport(upstream_ok())
    app.state.provider_registry.register(
        OpenAIAdapter(api_key=FAKE_KEY, transport=transport)
    )
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client, keys=keys, transport=transport, db_path=db_path
        )


def headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def chat(client: TestClient, key: str, payload: dict[str, Any]) -> Any:
    return client.post("/v1/chat/completions", json=payload, headers=headers(key))


def test_explicit_real_model_routes_to_openai(gateway: SimpleNamespace) -> None:
    response = chat(
        gateway.client,
        gateway.keys["openai"],
        {
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Say hello"}],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "openai"
    assert body["model"] == "gpt-4o-mini"
    assert body["choices"][0]["message"]["content"] == "Hello from gpt-4o-mini"
    assert body["usage"]["prompt_tokens"] == 5
    assert "selected=gpt-4o-mini" in body["gateway"]["routing"]["reason"]
    assert len(gateway.transport.calls) == 1
    call = gateway.transport.calls[0]
    assert call["url"] == "https://api.openai.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"


def test_upstream_5xx_normalized_to_503(gateway: SimpleNamespace) -> None:
    gateway.transport.response = HttpResponseData(
        status=500, headers={}, text='{"error": "boom"}'
    )
    response = chat(
        gateway.client,
        gateway.keys["openai"],
        {
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Say hello"}],
        },
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert FAKE_KEY not in response.text


def test_policy_denies_real_provider_before_call(gateway: SimpleNamespace) -> None:
    response = chat(
        gateway.client,
        gateway.keys["stub"],
        {
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Say hello"}],
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_policy_denied"
    assert gateway.transport.calls == []


def test_client_supplied_base_url_rejected(gateway: SimpleNamespace) -> None:
    # SSRF (T06): the request schema forbids URL fields outright
    # (extra=forbid ⇒ gateway validation error, provider never called).
    response = chat(
        gateway.client,
        gateway.keys["openai"],
        {
            "model": "gpt-4o-mini",
            "base_url": "http://169.254.169.254/latest/meta-data",
            "messages": [{"role": "user", "content": "Say hello"}],
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert gateway.transport.calls == []


def test_models_endpoint_lists_configured_provider_models(
    gateway: SimpleNamespace,
) -> None:
    response = gateway.client.get("/v1/models", headers=headers(gateway.keys["openai"]))
    assert response.status_code == 200
    ids = [m["id"] for m in response.json()["data"]]
    assert ids == ["gpt-4o-mini"]  # tenant allowlist pins the mini model
