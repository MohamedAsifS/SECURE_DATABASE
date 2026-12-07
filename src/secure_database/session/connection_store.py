"""Thread-safe PostgreSQL-backed store for session-scoped database engines.

Target database credentials are encrypted at rest with Fernet inside the built-in
session PostgreSQL database (`mcp_sessions`) and cached in memory as SQLAlchemy
engines for low-latency reuse across MCP tool calls.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock

from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    select,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from secure_database.database.engine import (
    DatabaseCredentials,
    build_postgres_engine,
    verify_read_only_connection,
)

SESSION_METADATA = MetaData()

MCP_SESSIONS_TABLE = Table(
    "mcp_sessions",
    SESSION_METADATA,
    Column("session_key", String, primary_key=True),
    Column("host", String, nullable=False),
    Column("port", Integer, nullable=False),
    Column("database_name", String, nullable=False),
    Column("username", String, nullable=False),
    Column("encrypted_password", Text, nullable=False),
    Column("ssl_mode", String, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


def _derive_fernet_cipher(secret: SecretStr | str) -> Fernet:
    """Derive a Fernet cipher from an explicit >= 32-character secret."""
    raw_secret = secret.get_secret_value() if isinstance(secret, SecretStr) else secret
    if not raw_secret or len(raw_secret) < 32:
        raise ValueError("SESSION_ENCRYPTION_SECRET must be at least 32 characters.")
    digest = hashlib.sha256(raw_secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


@dataclass(frozen=True)
class SessionConnection:
    """Active in-memory database connection metadata and engine for a session."""

    metadata: dict[str, str | int]
    fingerprint: tuple[str, int, str, str, str]
    engine: Engine


class SessionConnectionStore:
    """Manages session-scoped PostgreSQL engines backed by built-in session storage."""

    def __init__(
        self,
        *,
        session_database_url: str | None = None,
        encryption_secret: SecretStr | str | None = None,
        connect_timeout: int = 5,
        session_engine: Engine | None = None,
    ) -> None:
        if encryption_secret is None:
            raise ValueError("SESSION_ENCRYPTION_SECRET is required.")
        self._cipher = _derive_fernet_cipher(encryption_secret)
        self._connect_timeout = connect_timeout
        self._connections: dict[str, SessionConnection] = {}
        self._lock = Lock()
        self._schema_initialized = False

        if session_engine is not None:
            self._session_engine = session_engine
            self._owns_session_engine = False
        else:
            if not session_database_url or not session_database_url.strip():
                raise ValueError("SESSION_DATABASE_URL is required.")
            self._session_engine = create_engine(
                session_database_url.strip(),
                pool_pre_ping=True,
                connect_args={"connect_timeout": connect_timeout},
            )
            self._owns_session_engine = True

    def ensure_schema(self) -> None:
        """Create the `mcp_sessions` table if missing and verify session DB access."""
        if self._schema_initialized:
            return
        with self._lock:
            if self._schema_initialized:
                return
            SESSION_METADATA.create_all(self._session_engine)
            self._schema_initialized = True

    def ping_session_db(self) -> None:
        """Verify built-in session PostgreSQL connectivity for readiness probes."""
        with self._session_engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def connect(
        self,
        session_key: str,
        credentials: DatabaseCredentials,
    ) -> dict[str, str | int]:
        """Verify target read-only access, persist encrypted session state, and cache engine."""
        self.ensure_schema()

        # Step 1: Build and verify the target PostgreSQL engine inside a read-only transaction.
        # Why: Never save invalid or unreachable credentials into the session database.
        engine = build_postgres_engine(credentials, connect_timeout=self._connect_timeout)
        try:
            verify_read_only_connection(engine)
        except Exception:
            engine.dispose()
            raise

        # Step 2: Encrypt the target password and upsert the session row in session Postgres.
        # Why: Target passwords must never be stored in plaintext or lost on server restart.
        encrypted_password = self._cipher.encrypt(
            credentials.password.get_secret_value().encode("utf-8")
        ).decode("utf-8")
        metadata = credentials.safe_metadata()
        entry = SessionConnection(
            metadata=metadata,
            fingerprint=credentials.fingerprint(),
            engine=engine,
        )
        row_values = {
            "host": credentials.host,
            "port": credentials.port,
            "database_name": credentials.database_name,
            "username": credentials.username,
            "encrypted_password": encrypted_password,
            "ssl_mode": credentials.ssl_mode,
            "updated_at": datetime.now(UTC),
        }

        previous: SessionConnection | None = None
        try:
            with self._lock:
                self._upsert_session_row(session_key, row_values)
                previous = self._connections.get(session_key)
                self._connections[session_key] = entry
        except Exception:
            engine.dispose()
            raise

        if previous is not None and previous.engine is not engine:
            previous.engine.dispose()

        return dict(metadata)

    def get_engine(self, session_key: str) -> Engine | None:
        """Return the cached engine or hydrate it from persisted session Postgres."""
        with self._lock:
            entry = self._connections.get(session_key)
            if entry is not None:
                return entry.engine

        self.ensure_schema()
        row = self._load_session_row(session_key)
        if row is None:
            return None

        # Step 3: Decrypt persisted credentials and rebuild the read-only engine after restart.
        # Why: Hydrating lazily restores active MCP sessions without re-prompting the user.
        plain_password = self._cipher.decrypt(
            row["encrypted_password"].encode("utf-8")
        ).decode("utf-8")
        credentials = DatabaseCredentials(
            host=row["host"],
            port=row["port"],
            database_name=row["database_name"],
            username=row["username"],
            password=SecretStr(plain_password),
            ssl_mode=row["ssl_mode"],
        )

        engine = build_postgres_engine(credentials, connect_timeout=self._connect_timeout)
        try:
            verify_read_only_connection(engine)
        except Exception:
            engine.dispose()
            raise

        hydrated = SessionConnection(
            metadata=credentials.safe_metadata(),
            fingerprint=credentials.fingerprint(),
            engine=engine,
        )
        with self._lock:
            existing = self._connections.get(session_key)
            if existing is not None:
                engine.dispose()
                return existing.engine
            self._connections[session_key] = hydrated
            return hydrated.engine

    def get_status(self, session_key: str) -> dict[str, str | int] | None:
        """Return safe connection metadata for `session_key`, or `None` if disconnected."""
        with self._lock:
            entry = self._connections.get(session_key)
            if entry is not None:
                return dict(entry.metadata)

        self.ensure_schema()
        with self._session_engine.connect() as connection:
            row = (
                connection.execute(
                    select(
                        MCP_SESSIONS_TABLE.c.host,
                        MCP_SESSIONS_TABLE.c.port,
                        MCP_SESSIONS_TABLE.c.database_name,
                        MCP_SESSIONS_TABLE.c.username,
                        MCP_SESSIONS_TABLE.c.ssl_mode,
                    ).where(MCP_SESSIONS_TABLE.c.session_key == session_key)
                )
                .mappings()
                .first()
            )
        if row is None:
            return None

        return {
            "database_type": "postgresql",
            "host": row["host"],
            "port": row["port"],
            "database_name": row["database_name"],
            "username": row["username"],
            "ssl_mode": row["ssl_mode"],
            "access_mode": "read_only",
        }

    def disconnect(self, session_key: str) -> bool:
        """Dispose cached engine and delete persisted session state for `session_key`."""
        self.ensure_schema()
        with self._lock:
            entry = self._connections.pop(session_key, None)
            with self._session_engine.begin() as connection:
                result = connection.execute(
                    delete(MCP_SESSIONS_TABLE).where(
                        MCP_SESSIONS_TABLE.c.session_key == session_key
                    )
                )
            removed_row = (result.rowcount or 0) > 0

        if entry is not None:
            entry.engine.dispose()
        return entry is not None or removed_row

    def close_all(self) -> None:
        """Dispose cached engines on shutdown while keeping persisted Postgres sessions."""
        with self._lock:
            entries = list(self._connections.values())
            self._connections.clear()
        for entry in entries:
            entry.engine.dispose()
        if self._owns_session_engine:
            try:
                self._session_engine.dispose()
            except SQLAlchemyError:
                pass

    def _upsert_session_row(self, session_key: str, values: dict[str, object]) -> None:
        """Insert or update a session row inside the built-in session database."""
        with self._session_engine.begin() as connection:
            existing = connection.execute(
                select(MCP_SESSIONS_TABLE.c.session_key).where(
                    MCP_SESSIONS_TABLE.c.session_key == session_key
                )
            ).first()
            if existing is None:
                connection.execute(
                    MCP_SESSIONS_TABLE.insert().values(session_key=session_key, **values)
                )
            else:
                connection.execute(
                    MCP_SESSIONS_TABLE.update()
                    .where(MCP_SESSIONS_TABLE.c.session_key == session_key)
                    .values(**values)
                )

    def _load_session_row(self, session_key: str) -> dict | None:
        """Load the full encrypted session record from `mcp_sessions` if present."""
        with self._session_engine.connect() as connection:
            row = (
                connection.execute(
                    select(MCP_SESSIONS_TABLE).where(
                        MCP_SESSIONS_TABLE.c.session_key == session_key
                    )
                )
                .mappings()
                .first()
            )
        return dict(row) if row is not None else None
