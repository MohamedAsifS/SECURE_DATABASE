"""PostgreSQL engine creation and read-only connectivity verification."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError


class DatabaseCredentials(BaseModel):
    """Connection credentials provided by a user for a single MCP session.

    Using `SecretStr` for `password` ensures the secret is masked in reprs,
    tracebacks, and structured logs.
    """

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=1024)
    ssl_mode: Literal["require", "prefer", "disable"] = "require"

    def fingerprint(self) -> tuple[str, int, str, str, str]:
        """Return a non-secret tuple identifying the target connection parameters."""
        return (
            self.host,
            self.port,
            self.database_name,
            self.username,
            self.ssl_mode,
        )

    def safe_metadata(self) -> dict[str, str | int]:
        """Return connection details safe to display to users or AI clients."""
        return {
            "database_type": "postgresql",
            "host": self.host,
            "port": self.port,
            "database_name": self.database_name,
            "username": self.username,
            "ssl_mode": self.ssl_mode,
            "access_mode": "read_only",
        }


def build_postgres_engine(credentials: DatabaseCredentials, connect_timeout: int = 5) -> Engine:
    """Create a SQLAlchemy PostgreSQL engine with safe URL encoding and timeouts."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username=credentials.username,
        password=credentials.password.get_secret_value(),
        host=credentials.host,
        port=credentials.port,
        database=credentials.database_name,
        query={"sslmode": credentials.ssl_mode},
    )
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": connect_timeout},
    )


def verify_read_only_connection(engine: Engine) -> None:
    """Verify database connectivity inside an explicit read-only transaction."""
    try:
        with engine.begin() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        # Never surface raw SQLAlchemy/psycopg error details that could include credentials.
        raise ConnectionError(
            "Failed to connect to PostgreSQL. Check host, port, database name, username, "
            "password, and SSL settings."
        ) from error
