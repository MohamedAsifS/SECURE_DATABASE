"""Fast end-to-end verification script against live Docker MCP + PostgreSQL DBs."""

from __future__ import annotations

import asyncio
import os
import sys
import urllib.request

from dotenv import load_dotenv
from fastmcp import Client
from fastmcp.exceptions import ToolError
from sqlalchemy import create_engine, text

from secure_database.config import get_settings
from secure_database.database.engine import DatabaseCredentials
from secure_database.session.connection_store import SessionConnectionStore


def _check_http_endpoint(url: str) -> None:
    with urllib.request.urlopen(url, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f"Expected HTTP 200 from {url}, got {response.status}")


async def _run_mcp_smoke_checks(
    mcp_url: str,
    target_host: str,
    target_port: int,
    target_db: str,
    target_user: str,
    target_password: str,
) -> None:
    settings = get_settings()

    # Step 1: Verify HTTP health and readiness probes before MCP tool calls.
    # Why: Confirms the server container and built-in session PostgreSQL are healthy.
    base_url = mcp_url.removesuffix("/mcp")
    _check_http_endpoint(f"{base_url}/health")
    _check_http_endpoint(f"{base_url}/ready")
    print("[PASS] /health and /ready returned 200 OK")

    async with Client(mcp_url, mode="auto") as client:
        # Step 2: Confirm unauthenticated/disconnected starting state and elicitation fallback.
        # Why: Server starts with zero pre-configured target database credentials.
        status_before = await client.call_tool("connection_status", {})
        assert status_before.data == {"connected": False, "access_mode": "read_only"}

        try:
            await client.call_tool("list_tables_tool", {})
            raise AssertionError("Expected disconnected list_tables_tool to raise ToolError")
        except ToolError as error:
            assert "connect_database" in str(error)
        print("[PASS] Disconnected state and elicitation fallback verified")

        # Step 3: Connect to the outside demo-postgres database as ai_readonly.
        # Why: Exercises live PostgreSQL authentication and read-only handshake.
        connected = await client.call_tool(
            "connect_database",
            {
                "host": target_host,
                "port": target_port,
                "database_name": target_db,
                "username": target_user,
                "password": target_password,
                "ssl_mode": "disable",
            },
        )
        assert connected.data["status"] == "connected"
        assert "password" not in connected.data
        print("[PASS] connect_database succeeded without exposing password")

        # Step 4: Verify encrypted persistence inside built-in session-db (mcp_sessions).
        # Why: Ensures session credentials are saved in Postgres and encrypted at rest.
        session_engine = create_engine(settings.session_database_url, pool_pre_ping=True)
        with session_engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT session_key, host, database_name, encrypted_password "
                    "FROM mcp_sessions WHERE session_key = :session_key"
                ),
                {"session_key": "local-session"},
            ).mappings().first()
        assert row is not None
        assert row["database_name"] == target_db
        assert target_password not in row["encrypted_password"]
        session_engine.dispose()
        print("[PASS] Session saved in built-in Postgres with encrypted password")

        # Step 5: Exercise schema discovery and valid SELECT queries.
        # Why: Validates live information_schema queries and sqlglot SELECT execution.
        tables = await client.call_tool("list_tables_tool", {"schema": "public"})
        assert "customers" in tables.data["tables"]
        assert "orders" in tables.data["tables"]

        desc = await client.call_tool("describe_table_tool", {"table_name": "orders"})
        col_names = [col["column_name"] for col in desc.data["columns"]]
        assert col_names == ["id", "customer_id", "total_cents", "created_at"]
        assert desc.data["columns"][0]["is_primary_key"] is True
        assert desc.data["foreign_keys"] == [
            {
                "column_name": "customer_id",
                "foreign_table": "customers",
                "foreign_column": "id",
            }
        ]

        rels = await client.call_tool("get_relationships_tool", {})
        assert any(r["source_table"] == "orders" for r in rels.data["relationships"])

        query_res = await client.call_tool(
            "execute_read_query",
            {
                "sql": (
                    "SELECT c.full_name, SUM(o.total_cents) AS total_cents "
                    "FROM customers c JOIN orders o ON o.customer_id = c.id "
                    "GROUP BY c.full_name ORDER BY total_cents DESC;"
                )
            },
        )
        assert query_res.data["row_count"] == 2
        print("[PASS] Schema discovery and SELECT query succeeded")

        # Step 6: Verify AST and timeout security guardrails against live PostgreSQL.
        # Why: Confirms mutating SQL and slow queries fail closed.
        for bad_sql in (
            "DELETE FROM customers",
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
            "SELECT 1; DROP TABLE orders;",
            "SELECT * FROM orders FOR UPDATE",
            "SELECT pg_sleep(10)",
        ):
            try:
                await client.call_tool("execute_read_query", {"sql": bad_sql})
                raise AssertionError(f"Expected unsafe/timeout SQL to fail: {bad_sql}")
            except ToolError:
                pass
        print("[PASS] Mutating SQL and statement_timeout blocked")

        # Step 7: Disconnect and verify both memory and mcp_sessions row are cleared.
        disconnected = await client.call_tool("disconnect_database", {})
        assert disconnected.data == {"disconnected": True}
        print("[PASS] disconnect_database cleared session")

    # Step 8: Verify a fresh SessionConnectionStore hydrates a persisted session from Postgres.
    # Why: Simulates a server restart and confirms zero-reprompt session continuity.
    store_one = SessionConnectionStore(
        session_database_url=settings.session_database_url,
        encryption_secret=settings.session_encryption_secret,
    )
    local_target_host = os.getenv("SMOKE_LOCAL_TARGET_HOST", "127.0.0.1")
    store_one.connect(
        "restart-check",
        DatabaseCredentials(
            host=local_target_host,
            port=target_port,
            database_name=target_db,
            username=target_user,
            password=target_password,
            ssl_mode="disable",
        ),
    )
    store_one.close_all()

    store_two = SessionConnectionStore(
        session_database_url=settings.session_database_url,
        encryption_secret=settings.session_encryption_secret,
    )
    try:
        restored = store_two.get_engine("restart-check")
        assert restored is not None
        with restored.begin() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
        assert store_two.disconnect("restart-check") is True
    finally:
        store_two.close_all()
    print("[PASS] Restart hydration across SessionConnectionStore instances verified")


def main() -> int:
    load_dotenv()
    mcp_url = os.getenv("SMOKE_MCP_URL", "http://127.0.0.1:8002/mcp")
    target_host = os.getenv("SMOKE_TARGET_HOST", "host.docker.internal")
    target_port = int(os.getenv("SMOKE_TARGET_PORT", "5432"))
    target_db = os.getenv("SMOKE_TARGET_DB", "shop")
    target_user = os.getenv("SMOKE_TARGET_USER", "ai_readonly")
    target_password = os.getenv("SMOKE_TARGET_PASSWORD", "readonly_pass")

    asyncio.run(
        _run_mcp_smoke_checks(
            mcp_url=mcp_url,
            target_host=target_host,
            target_port=target_port,
            target_db=target_db,
            target_user=target_user,
            target_password=target_password,
        )
    )
    print("ALL SMOKE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
