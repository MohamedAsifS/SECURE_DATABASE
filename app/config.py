"""Validated deployment configuration."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    base_url: HttpUrl
    supabase_project_url: HttpUrl
    supabase_publishable_key: str
    supabase_jwt_algorithm: Literal["ES256", "RS256"] = "ES256"
    migration_database_url: SecretStr
    session_database_url: SecretStr
    session_encryption_secret: SecretStr = Field(min_length=32)
    local_postgres_demo: bool = False

    @property
    def local_postgres_enabled(self) -> bool:
        return self.local_postgres_demo and self.base_url.host in ("localhost", "127.0.0.1")

    @field_validator("supabase_project_url")
    @classmethod
    def supabase_api_origin(cls, value):
        if value.host in ("supabase.com", "www.supabase.com") or value.path not in (None, "/"):
            raise ValueError(
                "Use the project API origin https://PROJECT_REF.supabase.co, "
                "not the Supabase dashboard URL"
            )
        return value

    @field_validator("session_database_url", "migration_database_url")
    @classmethod
    def postgres_only(cls, value):
        from sqlalchemy.engine import make_url
        from sqlalchemy.exc import ArgumentError

        try:
            url = make_url(value.get_secret_value())
        except ArgumentError:
            raise ValueError("Expected a PostgreSQL connection URL") from None
        if url.drivername != "postgresql+psycopg" or url.query.get("sslmode") not in (
            "require",
            "verify-full",
        ):
            raise ValueError("Use a postgresql+psycopg URL with sslmode=require or verify-full")
        return value

    max_query_rows: int = Field(default=500, ge=1, le=50000)
    query_timeout_seconds: int = Field(default=5, ge=1, le=60)
    max_result_size_mb: int = Field(default=5, ge=1, le=100)
    max_concurrent_queries: int = Field(default=10, ge=1, le=100)


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        hints = {
            "base_url": "set the application origin, e.g. http://127.0.0.1:8002",
            "supabase_project_url": ("use https://PROJECT_REF.supabase.co, not a dashboard URL"),
            "supabase_publishable_key": "set your Supabase public publishable key",
            "migration_database_url": "set the Supabase owner connection URL with TLS for Alembic",
            "session_database_url": (
                "use the Supabase backend postgresql+psycopg URL "
                "with sslmode=require or verify-full"
            ),
            "session_encryption_secret": "set a stable secret of at least 32 characters",
        }
        problems = []
        for item in error.errors(include_input=False, include_context=False):
            field = str(item["loc"][0]) if item["loc"] else "configuration"
            kind = "missing" if item["type"] == "missing" else "invalid"
            problems.append(
                f"  - {field.upper()} ({kind}): {hints.get(field, 'check the allowed value')}"
            )
        raise RuntimeError(
            "Configuration is incomplete. Update .env using .env.example:\n"
            + "\n".join(problems)
            + "\nExisting .env files are preserved; old local database settings need updating."
        ) from None
    except (SettingsError, OSError):
        raise RuntimeError(
            "Unable to read configuration. Check .env format and permissions."
        ) from None
