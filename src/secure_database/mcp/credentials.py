"""Session resolution and automatic MCP credential elicitation."""

from __future__ import annotations

import logging
from typing import Literal

from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.server.elicitation import AcceptedElicitation
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.engine import Engine

from secure_database.database.engine import DatabaseCredentials
from secure_database.session.connection_store import SessionConnectionStore

logger = logging.getLogger(__name__)


class DatabaseCredentialPrompt(BaseModel):
    """Schema rendered by MCP clients that support interactive elicitation forms."""

    host: str = Field(
        default="localhost",
        title="Host",
        description="PostgreSQL server hostname or IP address.",
    )
    port: int = Field(
        default=5432,
        ge=1,
        le=65535,
        title="Port",
        description="PostgreSQL port number.",
    )
    database_name: str = Field(
        title="Database Name",
        description="Target PostgreSQL database name.",
    )
    username: str = Field(
        title="Username",
        description="PostgreSQL username (read-only role recommended).",
    )
    password: str = Field(
        title="Password",
        description="PostgreSQL password (held only in memory for this session).",
    )
    ssl_mode: Literal["require", "prefer", "disable"] = Field(
        default="prefer",
        title="SSL Mode",
        description="PostgreSQL SSL mode: require, prefer, or disable.",
    )


def resolve_session_key(ctx: Context) -> str:
    """Resolve a stable key for the current local or HTTP MCP session."""
    transport = getattr(ctx, "transport", None)
    is_modern = getattr(ctx, "_is_modern_protocol", None)
    if transport == "stdio" or (callable(is_modern) and is_modern()):
        return "local-session"
    try:
        return ctx.session_id
    except RuntimeError:
        return "local-session"


async def ensure_session_engine(
    ctx: Context,
    store: SessionConnectionStore,
    *,
    connect_timeout: int = 5,
) -> Engine:
    """Return the active DB engine for the session, or elicit credentials automatically."""
    session_key = resolve_session_key(ctx)
    try:
        engine = store.get_engine(session_key)
    except ConnectionError as error:
        raise ToolError(str(error)) from error
    if engine is not None:
        return engine

    try:
        result = await ctx.elicit(
            "Enter PostgreSQL credentials to establish a read-only connection for this session:",
            DatabaseCredentialPrompt,
        )
    except Exception as error:
        logger.debug(
            "MCP elicitation unavailable (%s); falling back to connect_database",
            type(error).__name__,
        )
        raise ToolError(
            "No PostgreSQL database is connected yet, and this client does not support "
            "automatic credential prompts. Please ask the user for host, port, database_name, "
            "username, password, and ssl_mode, then call the `connect_database` tool."
        ) from error

    if not isinstance(result, AcceptedElicitation):
        raise ToolError("Database connection cancelled by user. No credentials were stored.")

    prompt_data = result.data
    credentials = DatabaseCredentials(
        host=prompt_data.host,
        port=prompt_data.port,
        database_name=prompt_data.database_name,
        username=prompt_data.username,
        password=SecretStr(prompt_data.password),
        ssl_mode=prompt_data.ssl_mode,
    )
    try:
        metadata = store.connect(session_key, credentials)
    except ConnectionError as error:
        raise ToolError(str(error)) from error

    logger.info(
        "session_connected session=%s host=%s port=%s database=%s ssl_mode=%s",
        session_key,
        metadata["host"],
        metadata["port"],
        metadata["database_name"],
        metadata["ssl_mode"],
    )
    connected_engine = store.get_engine(session_key)
    if connected_engine is None:
        raise ToolError("Unable to initialize database engine for session.")
    return connected_engine
