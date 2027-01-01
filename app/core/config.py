"""Typed application settings (LLD.md §3).

Secrets are read from the environment only and are referenced elsewhere by
environment-variable *name* (e.g. ``credential_ref``), never inlined in code
or committed files. Variable names are fixed by ``.env.example``.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Gateway settings, overridable via environment variables."""

    # Process environment only: local .env files are loaded explicitly by the
    # runner (e.g. `uv run --env-file .env uvicorn ...`), never implicitly here.
    model_config = SettingsConfigDict(
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = Field(default="intelligent-model-router-gateway", alias="APP_NAME")
    app_version: str = Field(default="0.1.0", alias="APP_VERSION")
    environment: str = Field(default="local", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    redis_url: str | None = Field(default=None, alias="REDIS_URL")

    def require_database_url(self) -> str:
        """Return the configured database URL or fail fast with a clear error.

        The message never contains the URL/credentials themselves.
        """
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is not configured")
        return self.database_url

    def require_redis_url(self) -> str:
        """Return the configured Redis URL or fail fast with a clear error."""
        if not self.redis_url:
            raise RuntimeError("REDIS_URL is not configured")
        return self.redis_url
