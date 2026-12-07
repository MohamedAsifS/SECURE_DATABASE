import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from secure_database.database.engine import DatabaseCredentials
from secure_database.session.connection_store import MCP_SESSIONS_TABLE, SessionConnectionStore

TEST_SECRET = SecretStr("unit-test-encryption-secret-at-least-32-chars")


def _sample_credentials(host: str = "db.example.com") -> DatabaseCredentials:
    return DatabaseCredentials(
        host=host,
        port=5432,
        database_name="analytics",
        username="readonly_user",
        password=SecretStr("super-secret-password"),
        ssl_mode="require",
    )


def _memory_session_engine():
    return create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


class _FakeEngine:
    def __init__(self, label: str = ""):
        self.label = label
        self.disposed = False

    def dispose(self):
        self.disposed = True


def test_credentials_mask_password_in_repr_and_metadata():
    creds = _sample_credentials()
    assert "super-secret-password" not in repr(creds)
    assert "super-secret-password" not in str(creds)
    metadata = creds.safe_metadata()
    assert "password" not in metadata
    assert metadata["access_mode"] == "read_only"


def test_store_requires_explicit_secret_and_session_url():
    with pytest.raises(ValueError, match="SESSION_ENCRYPTION_SECRET"):
        SessionConnectionStore(
            session_database_url="postgresql+psycopg://u:p@localhost:5432/db",
            encryption_secret=None,
        )

    with pytest.raises(ValueError, match="at least 32 characters"):
        SessionConnectionStore(
            session_engine=_memory_session_engine(),
            encryption_secret="short",
        )

    with pytest.raises(ValueError, match="SESSION_DATABASE_URL"):
        SessionConnectionStore(
            session_database_url="",
            encryption_secret=TEST_SECRET,
        )


def test_store_isolates_sessions_encrypts_and_disposes_on_disconnect(monkeypatch):
    engines: list[_FakeEngine] = []

    def fake_build_engine(creds, connect_timeout=5):
        eng = _FakeEngine(creds.host)
        engines.append(eng)
        return eng

    monkeypatch.setattr(
        "secure_database.session.connection_store.build_postgres_engine",
        fake_build_engine,
    )
    monkeypatch.setattr(
        "secure_database.session.connection_store.verify_read_only_connection",
        lambda _eng: None,
    )

    session_engine = _memory_session_engine()
    store = SessionConnectionStore(
        encryption_secret=TEST_SECRET,
        session_engine=session_engine,
    )
    meta = store.connect("session-a", _sample_credentials("host-1"))
    assert meta["host"] == "host-1"
    assert store.get_engine("session-a") is engines[0]
    assert store.get_engine("session-b") is None

    with session_engine.connect() as conn:
        row = conn.execute(
            select(MCP_SESSIONS_TABLE).where(MCP_SESSIONS_TABLE.c.session_key == "session-a")
        ).mappings().first()
    assert row is not None
    assert row["encrypted_password"] != "super-secret-password"
    assert "super-secret-password" not in row["encrypted_password"]

    store.connect("session-a", _sample_credentials("host-2"))
    assert engines[0].disposed is True
    assert store.get_status("session-a")["host"] == "host-2"

    assert store.disconnect("session-a") is True
    assert engines[1].disposed is True
    assert store.get_status("session-a") is None
    assert store.disconnect("session-a") is False


def test_store_hydrates_persisted_session_across_store_restarts(monkeypatch):
    def fake_build_engine(creds, connect_timeout=5):
        return _FakeEngine(f"{creds.host}:{creds.password.get_secret_value()}")

    monkeypatch.setattr(
        "secure_database.session.connection_store.build_postgres_engine",
        fake_build_engine,
    )
    monkeypatch.setattr(
        "secure_database.session.connection_store.verify_read_only_connection",
        lambda _eng: None,
    )

    shared_session_engine = _memory_session_engine()
    store_one = SessionConnectionStore(
        encryption_secret=TEST_SECRET,
        session_engine=shared_session_engine,
    )
    store_one.connect("session-restart", _sample_credentials("host-restart"))
    store_one.close_all()

    store_two = SessionConnectionStore(
        encryption_secret=TEST_SECRET,
        session_engine=shared_session_engine,
    )
    status = store_two.get_status("session-restart")
    assert status is not None
    assert status["host"] == "host-restart"

    restored_engine = store_two.get_engine("session-restart")
    assert restored_engine is not None
    assert restored_engine.label == "host-restart:super-secret-password"


def test_store_disposes_candidate_engine_when_verification_fails(monkeypatch):
    fake_engine = _FakeEngine()
    monkeypatch.setattr(
        "secure_database.session.connection_store.build_postgres_engine",
        lambda _creds, connect_timeout=5: fake_engine,
    )

    def fail_verify(_eng):
        raise ConnectionError("Failed to connect")

    monkeypatch.setattr(
        "secure_database.session.connection_store.verify_read_only_connection",
        fail_verify,
    )

    store = SessionConnectionStore(
        encryption_secret=TEST_SECRET,
        session_engine=_memory_session_engine(),
    )
    with pytest.raises(ConnectionError):
        store.connect("session-a", _sample_credentials())

    assert fake_engine.disposed is True
    assert store.get_engine("session-a") is None
