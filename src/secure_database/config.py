"""Application configuration loaded from environment variables or `.env`."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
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
    mcp_port: int = Field(default=8000, ge=1, le=65535)

    max_query_rows: int = Field(default=500, ge=1, le=50_000)
    query_timeout_seconds: int = Field(default=5, ge=1, le=60)
    max_result_size_mb: int = Field(default=5, ge=1, le=100)

    default_ssl_mode: Literal["require", "prefer", "disable"] = "require"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    """Return a cached `Settings` instance."""
    return Settings()
