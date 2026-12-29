import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# hide_input_in_errors: a configuration error must never print secrets to the logs.
CONFIG = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)


class MigrationSettings(BaseSettings):
    """All Alembic needs, so migrations do not require the application's secrets."""

    model_config = CONFIG

    database_url: str | None = None
    migration_database_url: str | None = None  # Neon's direct connection string


class Settings(BaseSettings):
    """All configuration comes from environment variables or a local .env file."""

    model_config = CONFIG

    database_url: str
    # Normally detected from the host name ("-pooler"). Set only to override.
    db_pooler: bool | None = None
    # Safe default: an unconfigured deployment behaves like production.
    app_env: Literal["development", "test", "production"] = "production"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    jwt_secret: SecretStr = Field(min_length=32)
    access_token_minutes: int = Field(15, ge=1, le=60)
    refresh_token_days: int = Field(14, ge=1, le=90)
    idempotency_key_hours: int = Field(24, ge=1, le=720)

    # Overflow connections are closed when returned, so under load they are
    # reopened again and again. A fixed pool avoids that.
    db_pool_size: int = Field(10, ge=1, le=50)
    db_max_overflow: int = Field(0, ge=0, le=50)
    db_pool_timeout: float = Field(5, gt=0, le=60)
    db_ping_idle_seconds: float = Field(30, ge=0)
    db_pool_recycle: int = Field(300, ge=30)

    # Argon2id cost. Defaults match argon2-cffi. OWASP's minimum profile is
    # 19456 KiB, 2 iterations, 1 lane: less memory, but cheaper to brute-force.
    argon2_memory_kib: int = Field(65536, ge=19456)
    argon2_time_cost: int = Field(3, ge=2)
    argon2_parallelism: int = Field(4, ge=1)
    password_hash_concurrency: int = Field(2, ge=1, le=16)

    # Uvicorn reads WEB_CONCURRENCY as its worker count.
    web_concurrency: int = Field(1, ge=1, le=32)
    # In-memory limits are exact for one process. More processes need Redis.
    redis_url: str | None = None
    auth_rate_limit: int = Field(10, ge=1)  # requests per window
    payment_rate_limit: int = Field(60, ge=1)
    rate_limit_window_seconds: int = Field(60, ge=1)

    # Lists are given as JSON, for example ["https://app.example.com"]
    cors_origins: Annotated[list[str], NoDecode] = []
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1"]
    max_body_bytes: int = Field(16_384, ge=1024)
    metrics_token: SecretStr | None = None

    # Set by Vercel itself when "system environment variables" are exposed.
    vercel: str | None = None
    vercel_url: str | None = None
    vercel_branch_url: str | None = None
    vercel_project_production_url: str | None = None
    # Accept per-instance limits on Vercel (for example, with Vercel Firewall).
    rate_limit_per_instance: bool = False

    @property
    def on_vercel(self) -> bool:
        return self.vercel == "1"

    @field_validator("db_pooler", mode="before")
    @classmethod
    def empty_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("cors_origins", "allowed_hosts", mode="before")
    @classmethod
    def parse_list(cls, value: object) -> object:
        """Accept JSON (["a","b"]) or a plain comma-separated list (a,b)."""
        if not isinstance(value, str):
            return value
        if value.strip().startswith("["):
            return json.loads(value)
        return [item.strip() for item in value.split(",") if item.strip()]

    @model_validator(mode="after")
    def adjust_for_vercel(self) -> "Settings":
        if not self.on_vercel:
            return self
        own = (self.vercel_url, self.vercel_branch_url)
        hosts = [h for h in (*own, self.vercel_project_production_url) if h]
        self.allowed_hosts = [*self.allowed_hosts, *hosts]
        # Many short-lived instances share one database: keep each pool small.
        if "db_pool_size" not in self.model_fields_set:
            self.db_pool_size = 5
        return self

    @model_validator(mode="after")
    def check_production(self) -> "Settings":
        if self.app_env != "production":
            return self
        if self.web_concurrency > 1 and not self.redis_url:
            raise ValueError("REDIS_URL is required with more than one worker")
        if "*" in self.allowed_hosts or "*" in self.cors_origins:
            raise ValueError("Wildcard hosts and origins are not allowed in production")
        if self.on_vercel and not (self.redis_url or self.rate_limit_per_instance):
            raise ValueError(
                "On Vercel set REDIS_URL, or RATE_LIMIT_PER_INSTANCE=true to accept "
                "limits that each instance counts separately"
            )
        if not self.metrics_token or not self.metrics_token.get_secret_value():
            raise ValueError("METRICS_TOKEN is required in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
