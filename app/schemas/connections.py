from typing import Literal

from app.services.database import DatabaseCredentials


class ConnectionInput(DatabaseCredentials):
    """Browser-only credential input; never an MCP tool parameter."""

    ssl_mode: Literal["require", "verify-full"] = "require"
