"""Thread-safe in-memory store for session-scoped database engines.

Credentials are never persisted to disk or returned by MCP tools. Each session's
SQLAlchemy engine lives only in memory for the lifetime of the connection.
"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock

from sqlalchemy.engine import Engine

from secure_database.database.engine import (
    DatabaseCredentials,
    build_postgres_engine,
    verify_read_only_connection,
)


@dataclass(frozen=True)
class SessionConnection:
    """Active in-memory database connection metadata and engine for a session."""

    metadata: dict[str, str | int]
    fingerprint: tuple[str, int, str, str, str]
    engine: Engine


class SessionConnectionStore:
    """Manages ephemeral read-only PostgreSQL engines keyed by MCP session."""

    def __init__(self, connect_timeout: int = 5):
        self._connect_timeout = connect_timeout
        self._connections: dict[str, SessionConnection] = {}
        self._lock = Lock()

    def connect(
        self,
        session_key: str,
        credentials: DatabaseCredentials,
    ) -> dict[str, str | int]:
        """Validate credentials, verify read-only connectivity, and bind to the session."""
        engine = build_postgres_engine(credentials, connect_timeout=self._connect_timeout)
        try:
            verify_read_only_connection(engine)
        except Exception:
            engine.dispose()
            raise

        metadata = credentials.safe_metadata()
        entry = SessionConnection(
            metadata=metadata,
            fingerprint=credentials.fingerprint(),
            engine=engine,
        )

        previous: SessionConnection | None = None
        with self._lock:
            previous = self._connections.get(session_key)
            self._connections[session_key] = entry

        if previous is not None and previous.engine is not engine:
            previous.engine.dispose()

        return dict(metadata)

    def get_engine(self, session_key: str) -> Engine | None:
        """Return the active SQLAlchemy engine for `session_key`, or `None`."""
        with self._lock:
            entry = self._connections.get(session_key)
            return entry.engine if entry is not None else None

    def get_status(self, session_key: str) -> dict[str, str | int] | None:
        """Return safe connection metadata for `session_key`, or `None` if disconnected."""
        with self._lock:
            entry = self._connections.get(session_key)
            return dict(entry.metadata) if entry is not None else None

    def disconnect(self, session_key: str) -> bool:
        """Dispose and remove the active connection for `session_key`."""
        with self._lock:
            entry = self._connections.pop(session_key, None)
        if entry is None:
            return False
        entry.engine.dispose()
        return True

    def close_all(self) -> None:
        """Dispose all cached engines across all sessions (called on shutdown)."""
        with self._lock:
            entries = list(self._connections.values())
            self._connections.clear()
        for entry in entries:
            entry.engine.dispose()
