"""Async engine/session factories and the request-scoped session dependency.

PostgreSQL via the psycopg async driver in production; SQLite+aiosqlite in
tests. Transaction rule: the dependency commits on success *and* on domain
errors (``GatewayError``) so audit rows written before a rejection survive,
and rolls back on unexpected exceptions.
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from starlette.requests import Request

from app.core.config import Settings
from app.core.exceptions import DatabaseUnavailableError, GatewayError


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the async engine. Fails fast (secret-free) if unconfigured."""
    return create_async_engine(settings.require_database_url(), pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, committed on completion."""
    factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if factory is None:
        raise DatabaseUnavailableError()
    async with factory() as session:
        try:
            yield session
        except GatewayError:
            await session.commit()
            raise
        except Exception:
            await session.rollback()
            raise
        await session.commit()
