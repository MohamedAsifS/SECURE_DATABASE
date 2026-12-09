import pytest
from app.config import Settings
from app.services.sql_safety import ReadOnlyQueryExecutor
from sqlalchemy.exc import OperationalError


def _make_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "base_url": "https://mcp.example.com",
        "supabase_project_url": "https://test.supabase.co",
        "supabase_publishable_key": "test",
        "migration_database_url": "postgresql+psycopg://owner:p@host/db?sslmode=require",
        "session_database_url": "postgresql+psycopg://u:p@localhost:15433/mcp_sessions?sslmode=require",
        "session_encryption_secret": "unit-test-encryption-secret-at-least-32-chars",
    }
    defaults.update(overrides)
    return Settings(**defaults)


class _FakeResult:
    def __init__(self, columns: list[str], batches: list[list[tuple]]):
        self._columns = columns
        self._batches = list(batches)

    def keys(self):
        return self._columns

    def fetchmany(self, _size: int):
        if not self._batches:
            return []
        return self._batches.pop(0)


class _FakeConnection:
    def __init__(self, result: _FakeResult | None = None, raise_on_query: bool = False):
        self.executed_sql: list[str] = []
        self._result = result
        self._raise_on_query = raise_on_query

    def execute(self, statement):
        sql_text = str(statement)
        self.executed_sql.append(sql_text)
        if "SET TRANSACTION" in sql_text or "SET LOCAL" in sql_text:
            return None
        if self._raise_on_query:
            raise OperationalError("SELECT 1", {}, Exception("sensitive backend detail"))
        return self._result

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeEngine:
    def __init__(self, connection: _FakeConnection):
        self._connection = connection

    def begin(self):
        return self._connection


def test_executor_enforces_read_only_transaction_and_timeout():
    conn = _FakeConnection(_FakeResult(["id"], [[(1,), (2,)]]))
    executor = ReadOnlyQueryExecutor(
        _make_settings(max_query_rows=10, query_timeout_seconds=4, max_result_size_mb=5)
    )

    result = executor.execute(_FakeEngine(conn), "SELECT id FROM users")

    assert result.columns == ["id"]
    assert result.rows == [[1], [2]]
    assert result.row_count == 2
    assert result.truncated is False
    assert any("SET TRANSACTION READ ONLY" in sql for sql in conn.executed_sql)
    assert any("SET LOCAL statement_timeout = 4000" in sql for sql in conn.executed_sql)


def test_executor_detects_row_truncation():
    conn = _FakeConnection(_FakeResult(["id"], [[(1,), (2,), (3,)]]))
    executor = ReadOnlyQueryExecutor(
        _make_settings(max_query_rows=2, query_timeout_seconds=5, max_result_size_mb=5)
    )

    result = executor.execute(_FakeEngine(conn), "SELECT id FROM users")

    assert result.rows == [[1], [2]]
    assert result.row_count == 2
    assert result.truncated is True


def test_executor_enforces_result_size_limit():
    conn = _FakeConnection(_FakeResult(["payload"], [[("x" * 1_500_000,)]]))
    executor = ReadOnlyQueryExecutor(
        _make_settings(max_query_rows=50, query_timeout_seconds=5, max_result_size_mb=1)
    )

    with pytest.raises(ValueError, match="Result set exceeds 1 MB limit"):
        executor.execute(_FakeEngine(conn), "SELECT payload FROM docs")


def test_executor_sanitizes_sqlalchemy_errors():
    conn = _FakeConnection(raise_on_query=True)
    executor = ReadOnlyQueryExecutor(_make_settings())

    with pytest.raises(ValueError, match="Read-only query execution failed") as exc_info:
        executor.execute(_FakeEngine(conn), "SELECT 1")

    assert "sensitive backend detail" not in str(exc_info.value)
