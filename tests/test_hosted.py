import os
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from app.config import Settings
from app.services.connections import ConnectionStore
from app.services.database import DatabaseCredentials, build_postgres_engine
from fastmcp.server.auth import AccessToken
from starlette.testclient import TestClient

ENV = {
    "BASE_URL": "https://mcp.example.com",
    "SUPABASE_PROJECT_URL": "https://test.supabase.co",
    "SUPABASE_PUBLISHABLE_KEY": "test-public-key",
    "MIGRATION_DATABASE_URL": "postgresql+psycopg://owner:p@example.com/db?sslmode=require",
    "SESSION_DATABASE_URL": "postgresql+psycopg://u:p@example.com/db?sslmode=require",
    "SESSION_ENCRYPTION_SECRET": "test-encryption-secret-at-least-32-characters",
}
with patch.dict(os.environ, ENV):
    from app.main import create_app


@pytest.fixture(autouse=True)
def isolate_migrations(monkeypatch):
    monkeypatch.setattr("app.lifecycle.upgrade_database", lambda settings: None)


@pytest.fixture
def settings():
    return Settings(_env_file=None, **{k.lower(): v for k, v in ENV.items()})


class MemoryStore:
    def __init__(self):
        self.records = {}
        self.closed = False

    def ping(self):
        pass

    def close(self):
        self.closed = True

    def account_is_verified(self, user):
        return user.endswith(("1", "2", "4"))

    def status(self, user):
        return {"connected": user in self.records}

    def connect(self, user, creds):
        self.records[user] = creds
        return creds.safe_metadata()

    def disconnect(self, user):
        return {"disconnected": self.records.pop(user, None) is not None}


@pytest.fixture
def hosted(settings):
    store = MemoryStore()
    app = create_app(settings, store)
    auth = app.state.services.auth

    async def verify(value):
        account_ids = {"alice": "1", "bob": "2", "unverified": "3", "anonymous": "4"}
        if value not in account_ids:
            return None
        return AccessToken(
            token=value,
            client_id="test",
            scopes=[],
            claims={
                "sub": "00000000-0000-0000-0000-00000000000" + account_ids[value],
                "is_anonymous": value == "anonymous",
            },
        )

    auth.token_verifier.verify_token = verify
    with TestClient(app) as client:
        yield client, store
    assert store.closed


def credentials():
    return dict(
        host="db.example.com",
        database_name="sales",
        username="reader",
        password="secret-value",
        ssl_mode="require",
    )


def test_browser_auth_isolation_validation_and_lifecycle(hosted):
    client, store = hosted
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/connect").status_code == 200
    assert client.get("/api/connection").status_code == 401
    assert (
        client.get("/api/connection", headers={"Authorization": "Bearer expired"}).status_code
        == 401
    )
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}
    result = client.put("/api/connection", headers=alice, json=credentials())
    assert result.status_code == 200
    assert "secret-value" not in result.text
    assert client.get("/api/connection", headers=bob).json() == {"connected": False}
    assert client.delete("/api/connection", headers=bob).json() == {"disconnected": False}
    assert client.get("/api/connection", headers=alice).json() == {"connected": True}
    bad = credentials() | {"port": "secret-value"}
    response = client.put("/api/connection", headers=alice, json=bad)
    assert response.status_code == 422 and "secret-value" not in response.text
    assert client.delete("/api/connection", headers=alice).json() == {"disconnected": True}


def test_mcp_mount_and_oauth_discovery(hosted):
    client, _ = hosted
    response = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert response.status_code == 401
    assert "resource_metadata" in response.headers["www-authenticate"]
    response = client.get("/.well-known/oauth-protected-resource/mcp")
    assert response.status_code == 200
    assert "test.supabase.co" in response.text


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "192.168.1.1"])
def test_private_destinations_rejected(monkeypatch, ip):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", (ip, 5432))])
    with pytest.raises(ValueError, match="public addresses"):
        build_postgres_engine(DatabaseCredentials(**credentials()))


def test_public_address_is_pinned(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 5432))])
    captured = {}

    def capture(url, **kwargs):
        captured.update(kwargs)
        assert url.host == "db.example.com"

    monkeypatch.setattr("app.services.database.create_engine", capture)
    build_postgres_engine(DatabaseCredentials(**credentials()))
    assert captured["connect_args"]["hostaddr"] == "8.8.8.8"


class FakeDB:
    def __init__(self):
        self.rows = {}

    def connect(self):
        return self.begin()

    @contextmanager
    def begin(self):
        yield self

    def execute(self, sql, params):
        sql = str(sql)
        user = params["user_id"]
        if sql.startswith("INSERT"):
            self.rows[user] = params["encrypted"]
        elif sql.startswith("DELETE"):
            return SimpleNamespace(rowcount=int(self.rows.pop(user, None) is not None))
        else:
            assert "WHERE user_id=:user_id" in sql
            return SimpleNamespace(scalar_one_or_none=lambda: self.rows.get(user))

    def dispose(self):
        pass


def test_encrypted_storage_restart_and_disconnect(monkeypatch, settings):
    db = FakeDB()
    monkeypatch.setattr("app.services.connections.create_engine", lambda *a, **kw: db)
    disposed = []
    monkeypatch.setattr(
        "app.services.connections.build_postgres_engine",
        lambda *a, **kw: SimpleNamespace(dispose=lambda: disposed.append(True)),
    )
    monkeypatch.setattr("app.services.connections.verify_read_only_connection", lambda e: None)
    first = ConnectionStore(settings)
    user, other = str(uuid4()), str(uuid4())
    first.connect(user, DatabaseCredentials(**credentials()))
    assert "secret-value" not in db.rows[user]
    assert first.status(other)["connected"] is False
    first.close()
    restored = ConnectionStore(settings)
    assert restored.load(user).password.get_secret_value() == "secret-value"
    assert restored.disconnect(other) == {"disconnected": False}
    with restored.engine(user):
        pass
    assert len(disposed) == 2
    assert restored.disconnect(user) == {"disconnected": True}
    assert restored.load(user) is None


@pytest.mark.parametrize("url", ["sqlite:///local.db", "postgresql+psycopg://u:p@host/db"])
def test_store_requires_postgres_and_tls(settings, url):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **(settings.model_dump() | {"session_database_url": url}))


def test_authenticated_mcp_tools_and_setup_url(hosted):
    import json

    client, _ = hosted
    headers = {"Authorization": "Bearer alice", "Accept": "application/json, text/event-stream"}
    response = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "connect_database", "arguments": {}},
        },
    )
    assert response.status_code == 200
    if response.headers["content-type"].startswith("text/event-stream"):
        payload = json.loads(
            next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        )
    else:
        payload = response.json()
    assert not payload["result"].get("isError")
    assert "https://mcp.example.com/connect" in json.dumps(payload)


@pytest.mark.parametrize("url", ["not-a-url-secret", "postgresql+psycopg://u:secret@host/db"])
def test_configuration_errors_give_hints_without_values(monkeypatch, settings, url):
    import app.config as config
    from pydantic import ValidationError

    try:
        Settings(_env_file=None, **(settings.model_dump() | {"session_database_url": url}))
    except ValidationError as error:
        failure = error

    def invalid_settings():
        raise failure

    monkeypatch.setattr(config, "Settings", invalid_settings)
    config.get_settings.cache_clear()
    with pytest.raises(RuntimeError) as result:
        config.get_settings()
    assert "SESSION_DATABASE_URL (invalid)" in str(result.value)
    assert "sslmode=require" in str(result.value)
    assert "secret" not in str(result.value)


def test_missing_configuration_lists_fields_without_values(monkeypatch):
    import app.config as config
    from pydantic import ValidationError

    failure = ValidationError.from_exception_data(
        "Settings",
        [
            {"type": "missing", "loc": ("base_url",), "input": {"password": "sensitive"}},
            {"type": "missing", "loc": ("supabase_project_url",), "input": {}},
        ],
    )

    def invalid_settings():
        raise failure

    monkeypatch.setattr(config, "Settings", invalid_settings)
    config.get_settings.cache_clear()
    with pytest.raises(RuntimeError) as result:
        config.get_settings()
    assert "BASE_URL (missing)" in str(result.value)
    assert "SUPABASE_PROJECT_URL (missing)" in str(result.value)
    assert "sensitive" not in str(result.value)


def test_storage_startup_failure_is_actionable_and_closes_store(settings, caplog):
    store = MemoryStore()

    def unavailable():
        raise RuntimeError("sensitive-database-password")

    store.ping = unavailable
    with caplog.at_level("INFO", logger="uvicorn.error"):
        app = create_app(settings, store)
        with pytest.raises(RuntimeError) as result:
            with TestClient(app):
                pass
    assert "Alembic migration status" in str(result.value)
    assert "sensitive-database-password" not in str(result.value) + caplog.text
    assert "Startup 4/5" in caplog.text
    assert "Startup 5/5" not in caplog.text
    assert store.closed


def test_browser_routes_keep_public_configuration_and_assets(hosted):
    client, _ = hosted
    assert client.get("/config").json() == {
        "url": "https://test.supabase.co",
        "key": "test-public-key",
        "local_postgres_enabled": False,
    }
    for path in ("/", "/connect", "/oauth/consent"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
    assert client.get("/static/app.js").status_code == 200


def test_startup_migrates_before_storage_check(monkeypatch, settings):
    events = []
    store = MemoryStore()
    store.ping = lambda: events.append("storage")
    monkeypatch.setattr("app.lifecycle.upgrade_database", lambda s: events.append("migration"))
    with TestClient(create_app(settings, store)):
        assert events == ["migration", "storage"]
    assert store.closed


def test_showcase_startup_needs_only_restricted_credentials(monkeypatch):
    hosted_env = {key: value for key, value in ENV.items() if key != "MIGRATION_DATABASE_URL"}
    hosted_env["RUN_STARTUP_MIGRATIONS"] = "false"
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    with patch.dict(os.environ, hosted_env):
        settings = Settings(_env_file=None)
    monkeypatch.setattr(
        "app.lifecycle.upgrade_database", lambda _: pytest.fail("ECS runs migrations separately")
    )
    store = MemoryStore()
    with TestClient(create_app(settings, store)) as client:
        assert client.get("/ready").json() == {"status": "ready"}
    assert store.closed


def test_migration_failure_stops_startup_without_secrets(monkeypatch, settings, caplog):
    def fail(settings):
        raise RuntimeError("secret-owner-password")

    monkeypatch.setattr("app.lifecycle.upgrade_database", fail)
    store = MemoryStore()
    store.ping = lambda: pytest.fail("Storage must not be checked after failed migration")
    with pytest.raises(RuntimeError) as error:
        with TestClient(create_app(settings, store)):
            pass
    assert "MIGRATION_DATABASE_URL" in str(error.value)
    assert "secret-owner-password" not in str(error.value) + caplog.text
    assert store.closed


@pytest.mark.parametrize(
    "url",
    [
        "https://supabase.com/dashboard/project/testref",
        "https://testref.supabase.co/auth/v1",
    ],
)
def test_supabase_project_url_requires_api_origin(settings, url):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **(settings.model_dump() | {"supabase_project_url": url}))


@pytest.mark.parametrize("token", ["anonymous", "unverified"])
def test_unverified_accounts_cannot_access_connections_or_mcp(hosted, token):
    client, store = hosted
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/connection", headers=headers).status_code == 401
    assert client.put("/api/connection", headers=headers, json=credentials()).status_code == 401
    assert client.delete("/api/connection", headers=headers).status_code == 401
    headers["Accept"] = "application/json, text/event-stream"
    response = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "execute_read_query", "arguments": {"sql": "SELECT 1"}},
        },
    )
    assert response.status_code == 401
    assert store.records == {}


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_local_demo_pins_loopback_and_chooses_tls_automatically(monkeypatch, host):
    def unexpected_dns(*args, **kwargs):
        pytest.fail("Loopback must not depend on name resolution")

    def capture(url, **kwargs):
        assert url.query["sslmode"] == "disable"
        assert kwargs["connect_args"]["hostaddr"] == "127.0.0.1"

    monkeypatch.setattr("socket.getaddrinfo", unexpected_dns)
    monkeypatch.setattr("app.services.database.create_engine", capture)
    build_postgres_engine(
        DatabaseCredentials(**(credentials() | {"host": host, "ssl_mode": "verify-full"})),
        allow_local=True,
    )


def test_local_demo_keeps_tls_required_for_public_hosts(settings):
    assert not settings.model_copy(update={"local_postgres_demo": True}).local_postgres_enabled
    with pytest.raises(ValueError, match="TLS is required"):
        build_postgres_engine(
            DatabaseCredentials(**(credentials() | {"ssl_mode": "disable"})),
            allow_local=True,
        )
