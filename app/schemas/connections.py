from app.services.database import DatabaseCredentials


class ConnectionInput(DatabaseCredentials):
    """Browser-only credential input; never an MCP tool parameter."""
