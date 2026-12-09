"""Opt-in integration against a disposable PostgreSQL test database."""

import os

import pytest
from app.config import Settings
from app.services.sql_safety import ReadOnlyQueryExecutor
from sqlalchemy import create_engine, text


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="TEST_POSTGRES_URL not configured")
def test_real_postgres_readonly_and_timeout():
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    settings = Settings(
        _env_file=None,
        base_url="https://mcp.example.com",
        supabase_project_url="https://test.supabase.co",
        supabase_publishable_key="test",
        migration_database_url="postgresql+psycopg://owner:p@host/db?sslmode=require",
        session_database_url="postgresql+psycopg://u:p@host/db?sslmode=require",
        session_encryption_secret="test-secret-with-at-least-32-characters",
        query_timeout_seconds=1,
    )
    executor = ReadOnlyQueryExecutor(settings)
    try:
        assert executor.execute(engine, "SELECT 1").rows == [[1]]
        with pytest.raises(ValueError):
            executor.execute(engine, "SELECT pg_sleep(2)")
        with engine.begin() as connection:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            assert connection.execute(text("SHOW transaction_read_only")).scalar() == "on"
    finally:
        engine.dispose()
