"""Phase 6 redaction tests: no prompts or secrets in telemetry/persistence.

Sends a chat carrying a distinctive canary string, then proves the
canary (and the raw API key) appear in neither the Prometheus metrics
surface nor any persisted audit/usage metadata (HLD §9, SECURITY §5).
"""

import asyncio
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.database import models  # noqa: F401
from app.database.base import Base
from app.database.repositories import (
    ApiKeyRepository,
    TenantPolicyRepository,
    TenantRepository,
)
from app.database.session import create_session_factory
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine

PEPPER = "phase6-redaction-pepper"
CANARY = "CANARY-SECRET-PROMPT-7f3a9-do-not-leak"


async def _seed(url: str) -> str:
    engine = create_async_engine(url)
    factory = create_session_factory(engine)
    raw_key = ""
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            tenant = await TenantRepository().create(session, "tenant-redact")
            await TenantPolicyRepository().create(
                session,
                tenant_id=tenant.id,
                allowed_providers=["stub"],
                request_rate_limit={"window_s": 60, "max_requests": 120},
            )
            raw_key, prefix = generate_api_key()
            await ApiKeyRepository().create(
                session,
                tenant_id=tenant.id,
                key_prefix=prefix,
                key_hash=hash_api_key(raw_key, PEPPER),
                scopes=["chat:completions", "usage:read"],
            )
            await session.commit()
    finally:
        await engine.dispose()
    return raw_key


@pytest.fixture()
def gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    for key in ("DATABASE_URL", "REDIS_URL", "GWG_API_KEY_PEPPER"):
        monkeypatch.delenv(key, raising=False)
    db_path = tmp_path / "gwg-redaction.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    raw_key = asyncio.run(_seed(url))
    settings = Settings()
    settings.database_url = url
    settings.api_key_pepper = PEPPER
    app = create_app(settings)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, raw_key=raw_key, db_path=db_path)


def test_no_prompt_or_secret_in_metrics(gateway: SimpleNamespace) -> None:
    response = gateway.client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": f"echo {CANARY}"}]},
        headers={"Authorization": f"Bearer {gateway.raw_key}"},
    )
    assert response.status_code == 200, response.text

    metrics = gateway.client.get("/metrics")
    assert metrics.status_code == 200
    assert CANARY not in metrics.text
    assert gateway.raw_key not in metrics.text
    assert PEPPER not in metrics.text


def test_no_prompt_or_secret_in_persisted_metadata(gateway: SimpleNamespace) -> None:
    response = gateway.client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": f"echo {CANARY}"}]},
        headers={"Authorization": f"Bearer {gateway.raw_key}"},
    )
    assert response.status_code == 200, response.text

    connection = sqlite3.connect(gateway.db_path)
    try:
        audit_rows = connection.execute(
            "SELECT event_type, outcome, metadata FROM audit_events"
        ).fetchall()
        usage_rows = connection.execute(
            "SELECT provider, model, status FROM usage_records"
        ).fetchall()
    finally:
        connection.close()

    assert audit_rows, "expected audit rows to exist for inspection"
    for event_type, outcome, metadata in audit_rows:
        blob = f"{event_type} {outcome} {metadata}"
        assert CANARY not in blob
        assert gateway.raw_key not in blob
    for provider, model, status in usage_rows:
        blob = f"{provider} {model} {status}"
        assert CANARY not in blob
        assert gateway.raw_key not in blob
