"""FastMCP server entrypoint supporting stdio and Streamable HTTP transports."""

from __future__ import annotations

import argparse
import logging
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from sqlalchemy.exc import SQLAlchemyError
from starlette.requests import Request
from starlette.responses import JSONResponse

from secure_database.config import Settings, get_settings
from secure_database.mcp.tools import register_tools
from secure_database.security.guardrails import ReadOnlyQueryExecutor
from secure_database.session.connection_store import SessionConnectionStore

SERVER_INSTRUCTIONS = (
    "Read-only PostgreSQL MCP server. If no database is connected for the current session, "
    "tools automatically prompt the user for credentials via MCP elicitation (or instruct you "
    "to collect credentials and call `connect_database`). Only single read-only SELECT queries "
    "are permitted."
)


def create_server(
    settings: Settings | None = None,
    store: SessionConnectionStore | None = None,
) -> tuple[FastMCP, SessionConnectionStore]:
    """Build and configure the FastMCP server, session store, and read-only tools."""
    resolved_settings = settings or get_settings()
    logging.basicConfig(
        level=resolved_settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    resolved_store = store or SessionConnectionStore(
        session_database_url=resolved_settings.session_database_url,
        encryption_secret=resolved_settings.session_encryption_secret,
        connect_timeout=resolved_settings.query_timeout_seconds,
    )
    executor = ReadOnlyQueryExecutor(settings=resolved_settings)

    @asynccontextmanager
    async def server_lifespan(_server: FastMCP):
        # Step 1: Ensure built-in session PostgreSQL schema is ready before accepting requests.
        # Why: Fail closed on startup when session storage is unavailable.
        resolved_store.ensure_schema()
        try:
            yield
        finally:
            resolved_store.close_all()

    mcp = FastMCP(
        name="Secure Database MCP",
        instructions=SERVER_INSTRUCTIONS,
        lifespan=server_lifespan,
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "mode": "read_only"})

    @mcp.custom_route("/ready", methods=["GET"])
    async def ready(_request: Request) -> JSONResponse:
        try:
            resolved_store.ping_session_db()
        except SQLAlchemyError:
            return JSONResponse(
                {"status": "unavailable", "detail": "Session database is unavailable"},
                status_code=503,
            )
        return JSONResponse({"status": "ready", "mode": "read_only"})

    register_tools(mcp, store=resolved_store, executor=executor, settings=resolved_settings)
    return mcp, resolved_store


def create_http_app(settings: Settings | None = None):
    """ASGI factory returning the Streamable HTTP FastMCP app."""
    mcp, _store = create_server(settings=settings)
    return mcp.http_app(path="/mcp")


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for launching the Secure Database MCP server."""
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run the Secure Database MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=settings.mcp_transport,
        help="MCP transport mode (default from MCP_TRANSPORT, usually stdio).",
    )
    parser.add_argument("--host", default=settings.mcp_host, help="HTTP bind host.")
    parser.add_argument("--port", type=int, default=settings.mcp_port, help="HTTP bind port.")
    args = parser.parse_args(argv)

    mcp, _store = create_server(settings=settings)
    if args.transport == "http":
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
