import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool
from starlette.testclient import TestClient

from secure_database.config import Settings
from secure_database.security.guardrails import QueryResult
from secure_database.server import create_server
from secure_database.session.connection_store import SessionConnectionStore


class _DummyEngine:
    def dispose(self):
        return None


def _build_test_server():
    secret = "unit-test-encryption-secret-at-least-32-chars"
    settings = Settings(
        _env_file=None,
        session_database_url="postgresql+psycopg://u:p@localhost:15433/mcp_sessions",
        session_encryption_secret=secret,
    )
    session_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    store = SessionConnectionStore(
        encryption_secret=secret,
        session_engine=session_engine,
    )
    return create_server(settings, store=store)


def _patch_database_layer(monkeypatch):
    monkeypatch.setattr(
        "secure_database.session.connection_store.build_postgres_engine",
        lambda _creds, connect_timeout=5: _DummyEngine(),
    )
    monkeypatch.setattr(
        "secure_database.session.connection_store.verify_read_only_connection",
        lambda _eng: None,
    )
    monkeypatch.setattr(
        "secure_database.mcp.tools.list_tables",
        lambda _eng, schema="public": ["customers", "orders"],
    )
    monkeypatch.setattr(
        "secure_database.mcp.tools.describe_table",
        lambda _eng, table_name, schema="public": {
            "schema": schema,
            "table_name": table_name,
            "columns": [{"column_name": "id", "data_type": "integer", "is_primary_key": True}],
            "foreign_keys": [],
        },
    )
    monkeypatch.setattr(
        "secure_database.mcp.tools.get_relationships",
        lambda _eng, schema="public": [
            {
                "source_table": "orders",
                "source_column": "customer_id",
                "target_table": "customers",
                "target_column": "id",
            }
        ],
    )


async def test_mcp_auto_elicits_credentials_on_first_read_tool(monkeypatch):
    _patch_database_layer(monkeypatch)
    mcp, store = _build_test_server()
    elicit_calls = 0

    async def elicitation_handler(_message, response_type, _params, _ctx):
        nonlocal elicit_calls
        elicit_calls += 1
        return response_type(
            host="localhost",
            port=5432,
            database_name="shop",
            username="ai_readonly",
            password="secret-password",
            ssl_mode="prefer",
        )

    async with Client(mcp, elicitation_handler=elicitation_handler, mode="legacy") as client:
        tables = await client.call_tool("list_tables_tool", {})
        assert tables.data == {"schema": "public", "tables": ["customers", "orders"]}
        assert elicit_calls == 1

        # Second call reuses the already-connected session without re-prompting.
        status = await client.call_tool("connection_status", {})
        assert status.data["connected"] is True
        assert status.data["database_name"] == "shop"
        assert "password" not in status.data
        assert elicit_calls == 1

    store.close_all()


async def test_mcp_declined_elicitation_blocks_access(monkeypatch):
    _patch_database_layer(monkeypatch)
    mcp, store = _build_test_server()

    async def decline_handler(_message, _response_type, _params, _ctx):
        from mcp.types import ElicitResult

        return ElicitResult(action="decline")

    async with Client(mcp, elicitation_handler=decline_handler, mode="legacy") as client:
        with pytest.raises(ToolError, match="cancelled"):
            await client.call_tool("list_tables_tool", {})

        status = await client.call_tool("connection_status", {})
        assert status.data == {"connected": False, "access_mode": "read_only"}

    store.close_all()


async def test_mcp_connect_fallback_and_read_only_query_lifecycle(monkeypatch):
    _patch_database_layer(monkeypatch)
    mcp, store = _build_test_server()

    monkeypatch.setattr(
        "secure_database.security.guardrails.ReadOnlyQueryExecutor.execute",
        lambda _self, _eng, sql: (
            QueryResult(
                columns=["id", "email"],
                rows=[[1, "alice@example.com"]],
                row_count=1,
                execution_time_ms=3,
                truncated=False,
            )
            if sql.strip().upper().startswith("SELECT")
            else (_ for _ in ()).throw(
                ValueError("Operation 'Delete' is not allowed in read-only mode")
            )
        ),
    )

    async with Client(mcp, mode="auto") as client:
        with pytest.raises(ToolError, match="connect_database"):
            await client.call_tool("list_tables_tool", {})

        connected = await client.call_tool(
            "connect_database",
            {
                "host": "localhost",
                "port": 5432,
                "database_name": "shop",
                "username": "ai_readonly",
                "password": "secret",
                "ssl_mode": "prefer",
            },
        )
        assert connected.data["status"] == "connected"
        assert "password" not in connected.data

        query_out = await client.call_tool(
            "execute_read_query",
            {"sql": "SELECT id, email FROM users"},
        )
        assert query_out.data["row_count"] == 1
        assert query_out.data["rows"] == [[1, "alice@example.com"]]

        with pytest.raises(ToolError, match="not allowed"):
            await client.call_tool("execute_read_query", {"sql": "DELETE FROM users"})

        disconnected = await client.call_tool("disconnect_database", {})
        assert disconnected.data == {"disconnected": True}

    store.close_all()


def test_http_health_and_ready_routes(monkeypatch):
    mcp, store = _build_test_server()
    http_app = mcp.http_app(path="/mcp")
    client = TestClient(http_app)

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok", "mode": "read_only"}

    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready", "mode": "read_only"}

    def _fail_ping():
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    monkeypatch.setattr(store, "ping_session_db", _fail_ping)
    unready_resp = client.get("/ready")
    assert unready_resp.status_code == 503
    assert unready_resp.json()["status"] == "unavailable"
    store.close_all()
