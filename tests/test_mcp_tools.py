import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from starlette.testclient import TestClient

from secure_database.config import Settings
from secure_database.security.guardrails import QueryResult
from secure_database.server import create_server


class _DummyEngine:
    def dispose(self):
        return None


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
    mcp, store = create_server(Settings())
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
    mcp, store = create_server(Settings())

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
    mcp, store = create_server(Settings())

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


def test_http_health_route():
    mcp, store = create_server(Settings())
    http_app = mcp.http_app(path="/mcp")
    client = TestClient(http_app)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mode": "read_only"}
    store.close_all()
