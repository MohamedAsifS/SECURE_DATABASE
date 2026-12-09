"""PostgreSQL engine creation and read-only connectivity verification."""

from __future__ import annotations

import ipaddress
import socket
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError

LOOPBACK_NAMES = {"localhost", "127.0.0.1"}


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
    ssl_mode: Literal["require", "verify-full", "disable"] = "require"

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


def build_postgres_engine(
    credentials: DatabaseCredentials, connect_timeout: int = 5, *, allow_local: bool = False
) -> Engine:
    """Create a SQLAlchemy PostgreSQL engine with safe URL encoding and timeouts."""
    local = allow_local and credentials.host.lower() in LOOPBACK_NAMES
    if local:
        # Pin the demo to IPv4 loopback without consulting DNS or the hosts file.
        hostaddr = "127.0.0.1"
    else:
        if credentials.ssl_mode == "disable":
            raise ValueError("TLS is required outside local demo mode")
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(
                credentials.host, credentials.port, type=socket.SOCK_STREAM
            )
        }
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise ValueError("Database host must resolve exclusively to public addresses")
        hostaddr = sorted(addresses)[0]

    url = URL.create(
        drivername="postgresql+psycopg",
        username=credentials.username,
        password=credentials.password.get_secret_value(),
        host=credentials.host,
        port=credentials.port,
        database=credentials.database_name,
        query={"sslmode": "disable" if local else credentials.ssl_mode},
    )
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": connect_timeout,
            "hostaddr": hostaddr,
            "options": "-c default_transaction_read_only=on -c statement_timeout=5000",
        },
        pool_size=1,
        max_overflow=0,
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


def list_tables(engine: Engine, schema: str = "public") -> list[str]:
    """Return sorted base table names in the given schema."""
    query = text(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = :schema_name AND table_type = 'BASE TABLE'
        ORDER BY table_name
        """
    )
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(query, {"schema_name": schema}).fetchall()
    return [row[0] for row in rows]


def describe_table(engine: Engine, table_name: str, schema: str = "public") -> dict:
    """Return columns, primary keys, and foreign keys for a single table."""
    # Use pg_catalog for PK/FK metadata so least-privilege SELECT-only roles can inspect them.
    columns_query = text(
        """
        SELECT
            c.column_name,
            c.data_type,
            c.is_nullable,
            EXISTS (
                SELECT 1
                FROM pg_constraint con
                JOIN pg_class cls ON cls.oid = con.conrelid
                JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
                JOIN pg_attribute att
                  ON att.attrelid = cls.oid
                 AND att.attnum = ANY(con.conkey)
                WHERE con.contype = 'p'
                  AND nsp.nspname = c.table_schema
                  AND cls.relname = c.table_name
                  AND att.attname = c.column_name
            ) AS is_primary_key
        FROM information_schema.columns c
        WHERE c.table_schema = :schema_name AND c.table_name = :table_name
        ORDER BY c.ordinal_position
        """
    )

    fk_query = text(
        """
        SELECT
            att.attname AS column_name,
            fcls.relname AS foreign_table,
            fatt.attname AS foreign_column
        FROM pg_constraint con
        JOIN pg_class cls ON cls.oid = con.conrelid
        JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
        JOIN unnest(con.conkey, con.confkey)
             WITH ORDINALITY AS cols(con_attnum, conf_attnum, ord)
          ON TRUE
        JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = cols.con_attnum
        JOIN pg_class fcls ON fcls.oid = con.confrelid
        JOIN pg_attribute fatt ON fatt.attrelid = fcls.oid AND fatt.attnum = cols.conf_attnum
        WHERE con.contype = 'f'
          AND nsp.nspname = :schema_name
          AND cls.relname = :table_name
        ORDER BY att.attname
        """
    )

    params = {"schema_name": schema, "table_name": table_name}
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        columns = [dict(row._mapping) for row in connection.execute(columns_query, params)]
        foreign_keys = [dict(row._mapping) for row in connection.execute(fk_query, params)]

    return {
        "schema": schema,
        "table_name": table_name,
        "columns": columns,
        "foreign_keys": foreign_keys,
    }


def get_relationships(engine: Engine, schema: str = "public") -> list[dict]:
    """Return all foreign-key relationships within the given schema."""
    query = text(
        """
        SELECT
            cls.relname AS source_table,
            att.attname AS source_column,
            fcls.relname AS target_table,
            fatt.attname AS target_column
        FROM pg_constraint con
        JOIN pg_class cls ON cls.oid = con.conrelid
        JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
        JOIN unnest(con.conkey, con.confkey)
             WITH ORDINALITY AS cols(con_attnum, conf_attnum, ord)
          ON TRUE
        JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = cols.con_attnum
        JOIN pg_class fcls ON fcls.oid = con.confrelid
        JOIN pg_attribute fatt ON fatt.attrelid = fcls.oid AND fatt.attnum = cols.conf_attnum
        WHERE con.contype = 'f'
          AND nsp.nspname = :schema_name
        ORDER BY source_table, source_column
        """
    )
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(query, {"schema_name": schema}).fetchall()
    return [dict(row._mapping) for row in rows]
