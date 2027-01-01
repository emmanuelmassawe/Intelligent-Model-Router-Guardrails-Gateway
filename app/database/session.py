"""Async engine/session factories (PostgreSQL via psycopg async driver).

Phase 1 plumbing only: the application lifespan does not open connections
yet; Phase 2 wires these factories into startup/shutdown and repositories.
"""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the async engine. Fails fast (secret-free) if unconfigured."""
    return create_async_engine(settings.require_database_url(), pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)
