import pytest

from secure_database.security.sql_validator import SQLReadOnlyValidator


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id, name FROM users LIMIT 10",
        "SELECT 1;",
        "WITH active AS (SELECT id FROM users WHERE active = true) SELECT * FROM active",
        "SELECT id FROM a UNION ALL SELECT id FROM b",
    ],
)
def test_read_only_queries_allowed(sql: str):
    result = SQLReadOnlyValidator.validate_read_only(sql)
    assert "SELECT" in result.normalized_sql


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   ",
        "SELECT 1; SELECT 2;",
        "INSERT INTO users(id) VALUES (1)",
        "UPDATE users SET name = 'x'",
        "DELETE FROM users",
        "DROP TABLE users",
        "ALTER TABLE users ADD COLUMN x INT",
        "TRUNCATE TABLE users",
        "CREATE TABLE x(id INT)",
        "GRANT SELECT ON users TO test",
        "REVOKE SELECT ON users FROM test",
        "COPY users TO STDOUT",
        "SET statement_timeout = 0",
        "WITH deleted AS (DELETE FROM users RETURNING *) SELECT * FROM deleted",
        "SELECT * INTO backup_users FROM users",
        "SELECT * FROM users FOR UPDATE",
        "SELECT * FROM users FOR SHARE",
        "EXPLAIN ANALYZE DELETE FROM users",
    ],
)
def test_unsafe_or_mutating_queries_rejected(sql: str):
    with pytest.raises(ValueError):
        SQLReadOnlyValidator.validate_read_only(sql)
