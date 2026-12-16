"""Authenticated MCP tools; credentials are entered only in the browser."""

import logging
from dataclasses import asdict

from fastmcp.exceptions import ToolError

from app.auth import mcp_user
from app.services.database import describe_table, get_relationships, list_tables
from app.services.sql_safety import ReadOnlyQueryExecutor


def register_tools(mcp, store, settings, run):
    executor = ReadOnlyQueryExecutor(settings)

    async def query(operation):
        user = mcp_user()

        def execute():
            with store.engine(user) as engine:
                return operation(engine)

        try:
            return await run(execute)
        except Exception as error:
            logging.getLogger("uvicorn.error").warning(
                "MCP database operation failed (%s)", type(error).__name__
            )
            raise ToolError(
                "Database operation failed. Check your connection and read-only SQL."
            ) from None

    @mcp.tool
    async def connect_database() -> dict:
        """Open this URL to securely save or replace your PostgreSQL connection."""
        mcp_user()
        origin = settings.frontend_url or settings.base_url
        return {"setup_url": str(origin).rstrip("/") + "/connect"}

    @mcp.tool
    async def connection_status() -> dict:
        """Show your saved connection without credentials."""
        return await run(store.status, mcp_user())

    @mcp.tool
    async def disconnect_database() -> dict:
        """Delete your saved database connection across all your clients."""
        return await run(store.disconnect, mcp_user())

    @mcp.tool
    async def list_tables_tool(schema: str = "public") -> dict:
        """List tables in your database."""
        return await query(lambda engine: {"schema": schema, "tables": list_tables(engine, schema)})

    @mcp.tool
    async def describe_table_tool(table_name: str, schema: str = "public") -> dict:
        """Describe table columns and keys."""
        return await query(lambda engine: describe_table(engine, table_name, schema))

    @mcp.tool
    async def get_relationships_tool(schema: str = "public") -> dict:
        """List foreign keys in your database."""
        return await query(
            lambda engine: {"schema": schema, "relationships": get_relationships(engine, schema)}
        )

    @mcp.tool
    async def execute_read_query(sql: str) -> dict:
        """Execute a single read-only SELECT with resource limits."""
        return await query(lambda engine: asdict(executor.execute(engine, sql)))
