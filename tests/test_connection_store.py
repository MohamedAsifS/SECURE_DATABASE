import pytest
from pydantic import SecretStr

from secure_database.database.engine import DatabaseCredentials
from secure_database.session.connection_store import SessionConnectionStore


def _sample_credentials(host: str = "db.example.com") -> DatabaseCredentials:
    return DatabaseCredentials(
        host=host,
        port=5432,
        database_name="analytics",
        username="readonly_user",
        password=SecretStr("super-secret-password"),
        ssl_mode="require",
    )


class _FakeEngine:
    def __init__(self):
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


def test_store_isolates_sessions_and_disposes_on_replace_and_disconnect(monkeypatch):
    engines: list[_FakeEngine] = []

    def fake_build_engine(_creds, connect_timeout=5):
        eng = _FakeEngine()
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

    store = SessionConnectionStore()
    meta = store.connect("session-a", _sample_credentials("host-1"))
    assert meta["host"] == "host-1"
    assert store.get_engine("session-a") is engines[0]
    assert store.get_engine("session-b") is None

    store.connect("session-a", _sample_credentials("host-2"))
    assert engines[0].disposed is True
    assert store.get_status("session-a")["host"] == "host-2"

    assert store.disconnect("session-a") is True
    assert engines[1].disposed is True
    assert store.get_status("session-a") is None
    assert store.disconnect("session-a") is False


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

    store = SessionConnectionStore()
    with pytest.raises(ConnectionError):
        store.connect("session-a", _sample_credentials())

    assert fake_engine.disposed is True
    assert store.get_engine("session-a") is None
