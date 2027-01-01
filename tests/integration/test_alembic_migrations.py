"""Alembic migrations apply cleanly from an empty database.

Uses a temporary SQLite database locally/CI (Phase 1 baseline has no tables
yet); CI additionally runs `alembic upgrade head` against real PostgreSQL 16.
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect


def test_alembic_upgrade_head_on_empty_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "migration-test.db"
    url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", url)

    config = Config("alembic.ini")
    command.upgrade(config, "head")

    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "alembic_version" in tables
        # Phase 2 tables (LLD.md §2 subset) must exist after upgrade.
        assert {"tenants", "api_keys", "tenant_policies", "audit_events"} <= tables

        head = ScriptDirectory.from_config(config).get_current_head()
        assert head is not None
        with engine.connect() as connection:
            version = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()
        assert version == head
    finally:
        engine.dispose()
