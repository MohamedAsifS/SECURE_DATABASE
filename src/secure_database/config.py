"""Application configuration loaded from environment variables or `.env`."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the Secure Database MCP server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mcp_transport: Literal["stdio", "http"] = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = Field(default=8002, ge=1, le=65535)

    # Built-in PostgreSQL session store and encryption key (fail closed when missing).
    session_database_url: str = Field(min_length=1)
    session_encryption_secret: SecretStr = Field(min_length=32)

    max_query_rows: int = Field(default=500, ge=1, le=50_000)
    query_timeout_seconds: int = Field(default=5, ge=1, le=60)
    max_result_size_mb: int = Field(default=5, ge=1, le=100)

    default_ssl_mode: Literal["require", "prefer", "disable"] = "require"
    log_level: str = "INFO"

    @field_validator("session_database_url")
    @classmethod
    def _require_postgres_url(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized.startswith(("postgresql://", "postgresql+psycopg://")):
            raise ValueError(
                "SESSION_DATABASE_URL must be a PostgreSQL URL "
                "(postgresql:// or postgresql+psycopg://)"
            )
        return normalized


@lru_cache
def get_settings() -> Settings:
    """Return a cached `Settings` instance."""
    return Settings()
