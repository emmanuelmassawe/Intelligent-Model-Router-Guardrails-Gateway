"""Typed application settings (LLD.md §3).

Secrets are read from the process environment only and are referenced
elsewhere by environment-variable *name* (e.g. ``credential_ref``), never
inlined in code or committed files. Local ``.env`` files are loaded
explicitly by the runner (``uv run --env-file .env ...``), never implicitly.
Variable names are fixed by ``.env.example``.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Gateway settings, overridable via environment variables."""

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
    # HMAC pepper for API-key hashing (LLD.md §1.1). Dedicated secret; the
    # API-key hashes in the database are useless without it.
    api_key_pepper: str | None = Field(default=None, alias="GWG_API_KEY_PEPPER")
    # Phase 3 guardrails (LLD.md §1.5, ADR-0004). Disabling NeMo keeps the
    # deterministic layer; with fail_closed, a NeMo error blocks the rail
    # instead of passing it.
    guardrails_enabled: bool = Field(default=True, alias="GUARDRAILS_ENABLED")
    nemo_config_path: str = Field(default="configs/nemo", alias="NEMO_CONFIG_PATH")
    guardrails_fail_closed: bool = Field(default=True, alias="GUARDRAILS_FAIL_CLOSED")
    guardrails_timeout_seconds: float = Field(
        default=30.0, alias="GUARDRAILS_TIMEOUT_SECONDS"
    )
    guardrails_max_message_chars: int = Field(
        default=8000, alias="GUARDRAILS_MAX_MESSAGE_CHARS"
    )
    guardrails_max_output_chars: int = Field(
        default=32000, alias="GUARDRAILS_MAX_OUTPUT_CHARS"
    )
    # Phase 5 providers (LLD.md §1.7). Keys are optional: an adapter is
    # built only when its key is present. Values live in server env /
    # secret manager only — never in code, config files, or requests.
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    anthropic_api_key: str | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    custom_provider_base_url: str | None = Field(
        default=None, alias="CUSTOM_PROVIDER_BASE_URL"
    )
    custom_provider_api_key: str | None = Field(
        default=None, alias="CUSTOM_PROVIDER_API_KEY"
    )
    # Comma-separated model ids served by the custom endpoint.
    custom_provider_models: str = Field(default="", alias="CUSTOM_PROVIDER_MODELS")
    provider_timeout_seconds: float = Field(
        default=60.0, alias="PROVIDER_TIMEOUT_SECONDS"
    )
    # Phase 6 reliability (bounded retries + circuit breaker, LLD §1.8).
    reliability_per_candidate_attempts: int = Field(
        default=2, alias="RELIABILITY_PER_CANDIDATE_ATTEMPTS"
    )
    reliability_max_total_attempts: int = Field(
        default=4, alias="RELIABILITY_MAX_TOTAL_ATTEMPTS"
    )
    reliability_base_backoff_seconds: float = Field(
        default=0.2, alias="RELIABILITY_BASE_BACKOFF_SECONDS"
    )
    reliability_max_backoff_seconds: float = Field(
        default=5.0, alias="RELIABILITY_MAX_BACKOFF_SECONDS"
    )
    reliability_jitter: bool = Field(default=False, alias="RELIABILITY_JITTER")
    circuit_failure_threshold: int = Field(default=3, alias="CIRCUIT_FAILURE_THRESHOLD")
    circuit_cooldown_seconds: float = Field(
        default=30.0, alias="CIRCUIT_COOLDOWN_SECONDS"
    )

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

    def require_api_key_pepper(self) -> str:
        """Return the API-key pepper or fail fast (message contains no secret)."""
        if not self.api_key_pepper:
            raise RuntimeError("GWG_API_KEY_PEPPER is not configured")
        return self.api_key_pepper
