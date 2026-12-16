"""User-owned encrypted connections. No persistent target pools or shared sessions."""

import base64
import hashlib
import json
from contextlib import contextmanager

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, text

from app.services.database import (
    LOOPBACK_NAMES,
    DatabaseCredentials,
    build_postgres_engine,
    verify_read_only_connection,
)


class ConnectionStore:
    def __init__(self, settings):
        self.settings = settings
        self.db = create_engine(
            settings.session_database_url.get_secret_value(),
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=0,
        )
        self.cipher = Fernet(
            base64.urlsafe_b64encode(
                hashlib.sha256(
                    settings.session_encryption_secret.get_secret_value().encode()
                ).digest()
            )
        )

    def ping(self):
        with self.db.connect() as conn:
            conn.execute(text("SELECT user_id FROM private.database_connections LIMIT 0"))
            conn.execute(text("SELECT id_hash FROM private.browser_sessions LIMIT 0"))
            conn.execute(text("SELECT private.account_is_verified(NULL::uuid)"))

    def account_is_verified(self, user_id: str) -> bool:
        with self.db.connect() as conn:
            return conn.execute(
                text("SELECT private.account_is_verified(CAST(:user_id AS uuid))"),
                {"user_id": user_id},
            ).scalar_one()

    def connect(self, user_id, credentials):
        engine = self._target_engine(credentials)
        try:
            verify_read_only_connection(engine)
        finally:
            engine.dispose()
        payload = credentials.model_dump()
        if self.settings.local_postgres_enabled and credentials.host.lower() in LOOPBACK_NAMES:
            payload["ssl_mode"] = "disable"
        payload["password"] = credentials.password.get_secret_value()
        encrypted = self.cipher.encrypt(json.dumps(payload).encode()).decode()
        with self.db.begin() as conn:
            conn.execute(
                text("""INSERT INTO private.database_connections
                    (user_id, encrypted_credentials)
                VALUES (:user_id, :encrypted)
                ON CONFLICT(user_id) DO UPDATE SET
                    encrypted_credentials=EXCLUDED.encrypted_credentials,
                updated_at=now()"""),
                {"user_id": user_id, "encrypted": encrypted},
            )
        return {**credentials.safe_metadata(), "ssl_mode": payload["ssl_mode"]}

    def load(self, user_id):
        with self.db.connect() as conn:
            encrypted = conn.execute(
                text(
                    "SELECT encrypted_credentials FROM private.database_connections "
                    "WHERE user_id=:user_id"
                ),
                {"user_id": user_id},
            ).scalar_one_or_none()
        if encrypted is None:
            return None
        return DatabaseCredentials.model_validate_json(self.cipher.decrypt(encrypted.encode()))

    def status(self, user_id):
        try:
            credentials = self.load(user_id)
        except InvalidToken:
            return {"connected": False, "access_mode": "read_only", "requires_reconnect": True}
        return (
            {"connected": True, **credentials.safe_metadata()}
            if credentials
            else {"connected": False, "access_mode": "read_only"}
        )

    @contextmanager
    def engine(self, user_id):
        credentials = self.load(user_id)
        if credentials is None:
            raise ValueError("No database connected. Use connect_database to open database setup.")
        engine = self._target_engine(credentials)
        try:
            yield engine
        finally:
            engine.dispose()

    def _target_engine(self, credentials):
        return build_postgres_engine(
            credentials,
            self.settings.query_timeout_seconds,
            allow_local=self.settings.local_postgres_enabled,
        )

    def disconnect(self, user_id):
        with self.db.begin() as conn:
            result = conn.execute(
                text("DELETE FROM private.database_connections WHERE user_id=:user_id"),
                {"user_id": user_id},
            )
        return {"disconnected": result.rowcount > 0}

    def close(self):
        self.db.dispose()
