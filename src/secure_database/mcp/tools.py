"""MCP tool definitions for credential connection, schema discovery, and read-only queries."""

from __future__ import annotations

import logging
import time
from typing import Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import SecretStr

from secure_database.config import Settings
from secure_database.database.engine import DatabaseCredentials
from secure_database.database.introspection import describe_table, get_relationships, list_tables
from secure_database.mcp.credentials import ensure_session_engine, resolve_session_key
from secure_database.security.guardrails import ReadOnlyQueryExecutor
from secure_database.session.connection_store import SessionConnectionStore

logger = logging.getLogger(__name__)

READ_ONLY_ANNOTATION = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


def register_tools(
    mcp: FastMCP,
    store: SessionConnectionStore,
    executor: ReadOnlyQueryExecutor,
    settings: Settings,
) -> None:
    """Register all connection-lifecycle and read-only database tools on `mcp`."""

    @mcp.tool
    async def connect_database(
        host: str,
        database_name: str,
        username: str,
        password: str,
        port: int = 5432,
        ssl_mode: Literal["require", "prefer", "disable"] | None = None,
        ctx: Context | None = None,
    ) -> dict:
        """Connect to a PostgreSQL database in strict read-only mode for this session.

        Use this tool when the user provides database credentials directly or when
        the MCP client does not support interactive credential elicitation.
        """
        session_key = resolve_session_key(ctx) if ctx is not None else "local-session"
        credentials = DatabaseCredentials(
            host=host,
            port=port,
            database_name=database_name,
            username=username,
            password=SecretStr(password),
            ssl_mode=ssl_mode or settings.default_ssl_mode,
        )
        try:
            metadata = store.connect(session_key, credentials)
        except ConnectionError as error:
            raise ToolError(str(error)) from error

        logger.info(
            "tool=connect_database session=%s host=%s port=%s database=%s ssl_mode=%s",
            session_key,
            metadata["host"],
            metadata["port"],
            metadata["database_name"],
            metadata["ssl_mode"],
        )
        return {"status": "connected", **metadata}

    @mcp.tool(annotations=READ_ONLY_ANNOTATION)
    async def connection_status(ctx: Context) -> dict:
        """Return safe connection metadata for the current session (never includes passwords)."""
        session_key = resolve_session_key(ctx)
        status = store.get_status(session_key)
        if status is None:
            return {"connected": False, "access_mode": "read_only"}
        return {"connected": True, **status}

    @mcp.tool
    async def disconnect_database(ctx: Context) -> dict:
        """Close the active database connection and clear session credentials from memory."""
        session_key = resolve_session_key(ctx)
        disconnected = store.disconnect(session_key)
        logger.info(
            "tool=disconnect_database session=%s disconnected=%s",
            session_key,
            disconnected,
        )
        return {"disconnected": disconnected}

    @mcp.tool(annotations=READ_ONLY_ANNOTATION)
    async def list_tables_tool(schema: str = "public", ctx: Context | None = None) -> dict:
        """List all base tables in the connected PostgreSQL database schema."""
        if ctx is None:
            raise ToolError("MCP request context is required.")
        started = time.perf_counter()
        engine = await ensure_session_engine(
            ctx, store, connect_timeout=settings.query_timeout_seconds
        )
        tables = list_tables(engine, schema=schema)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "tool=list_tables schema=%s rows=%s execution_ms=%s",
            schema,
            len(tables),
            elapsed_ms,
        )
        return {"schema": schema, "tables": tables}

    @mcp.tool(annotations=READ_ONLY_ANNOTATION)
    async def describe_table_tool(
        table_name: str,
        schema: str = "public",
        ctx: Context | None = None,
    ) -> dict:
        """Describe columns, data types, primary keys, and foreign keys of a table."""
        if ctx is None:
            raise ToolError("MCP request context is required.")
        started = time.perf_counter()
        engine = await ensure_session_engine(
            ctx, store, connect_timeout=settings.query_timeout_seconds
        )
        description = describe_table(engine, table_name=table_name, schema=schema)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "tool=describe_table schema=%s table=%s execution_ms=%s",
            schema,
            table_name,
            elapsed_ms,
        )
        return description

    @mcp.tool(annotations=READ_ONLY_ANNOTATION)
    async def get_relationships_tool(schema: str = "public", ctx: Context | None = None) -> dict:
        """List all foreign-key relationships between tables in the schema."""
        if ctx is None:
            raise ToolError("MCP request context is required.")
        started = time.perf_counter()
        engine = await ensure_session_engine(
            ctx, store, connect_timeout=settings.query_timeout_seconds
        )
        relationships = get_relationships(engine, schema=schema)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "tool=get_relationships schema=%s rows=%s execution_ms=%s",
            schema,
            len(relationships),
            elapsed_ms,
        )
        return {"schema": schema, "relationships": relationships}

    @mcp.tool(annotations=READ_ONLY_ANNOTATION)
    async def execute_read_query(sql: str, ctx: Context | None = None) -> dict:
        """Validate and execute a single read-only SELECT query with row, time, and size limits."""
        if ctx is None:
            raise ToolError("MCP request context is required.")
        engine = await ensure_session_engine(
            ctx, store, connect_timeout=settings.query_timeout_seconds
        )
        try:
            result = executor.execute(engine, sql)
        except ValueError as error:
            raise ToolError(str(error)) from error

        logger.info(
            "tool=execute_read_query rows=%s truncated=%s execution_ms=%s",
            result.row_count,
            result.truncated,
            result.execution_time_ms,
        )
        return {
            "columns": result.columns,
            "rows": result.rows,
            "row_count": result.row_count,
            "truncated": result.truncated,
            "execution_time_ms": result.execution_time_ms,
        }
