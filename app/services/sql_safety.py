"""Layer 1 security: AST-level PostgreSQL read-only query validation via sqlglot."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

import sqlglot
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlglot import exp

from app.config import Settings, get_settings

# Expression node types that mutate data, schema, permissions, or session state.
BLOCKED_EXPRESSIONS: set[type[exp.Expression]] = {
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Create,
    exp.Grant,
    exp.Revoke,
    exp.Command,
    exp.Merge,
    exp.Into,
    exp.Lock,
    exp.Returning,
}

for _expression_name in (
    "Set",
    "Call",
    "Execute",
    "Analyze",
    "Vacuum",
    "Copy",
    "Pragma",
    "Transaction",
    "Commit",
    "Rollback",
):
    _expr_type = getattr(exp, _expression_name, None)
    if _expr_type is not None:
        BLOCKED_EXPRESSIONS.add(_expr_type)

BLOCKED_TUPLE = tuple(BLOCKED_EXPRESSIONS)

ALLOWED_ROOT_EXPRESSIONS = (
    exp.Select,
    exp.Union,
    exp.With,
    exp.Subquery,
    exp.Values,
    exp.Paren,
)


@dataclass(frozen=True)
class QueryValidationResult:
    """Validated and normalized single read-only SQL query."""

    normalized_sql: str


class SQLReadOnlyValidator:
    """Parses SQL into an AST and rejects anything other than a single read-only SELECT."""

    @staticmethod
    def validate_read_only(sql: str) -> QueryValidationResult:
        if not sql or not sql.strip():
            raise ValueError("SQL query must not be empty")

        try:
            parsed_statements = [
                stmt for stmt in sqlglot.parse(sql, read="postgres") if stmt is not None
            ]
        except sqlglot.errors.ParseError as error:
            raise ValueError("Unable to parse SQL query") from error

        if len(parsed_statements) != 1:
            raise ValueError("Only a single read-only SELECT statement is allowed")

        parsed = parsed_statements[0]
        if not isinstance(parsed, ALLOWED_ROOT_EXPRESSIONS):
            raise ValueError("Only read-only SELECT queries are allowed")

        # Walk the entire AST so data-modifying CTEs, SELECT INTO, and FOR UPDATE are blocked.
        for node in parsed.walk():
            if isinstance(node, BLOCKED_TUPLE):
                raise ValueError(
                    f"Operation '{type(node).__name__}' is not allowed in read-only mode"
                )

        if parsed.find(exp.Select) is None:
            raise ValueError("Query must contain a SELECT statement")

        return QueryValidationResult(normalized_sql=parsed.sql(dialect="postgres"))


@dataclass(frozen=True)
class QueryResult:
    """Structured result returned from a read-only SQL execution."""

    columns: list[str]
    rows: list[list]
    row_count: int
    execution_time_ms: int
    truncated: bool


class ReadOnlyQueryExecutor:
    """Executes validated SQL queries inside strict read-only PostgreSQL guardrails."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def execute(self, engine: Engine, sql: str) -> QueryResult:
        """Validate, bound, and run `sql` in a read-only transaction with timeouts."""
        validated = SQLReadOnlyValidator.validate_read_only(sql)
        row_limit = self.settings.max_query_rows
        # Fetch one extra row to detect truncation without exceeding max_query_rows in output.
        bounded_sql = (
            f"SELECT * FROM ({validated.normalized_sql}) AS mcp_read_query LIMIT {row_limit + 1}"
        )

        started = time.perf_counter()
        max_size_bytes = self.settings.max_result_size_mb * 1024 * 1024

        try:
            with engine.begin() as connection:
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(
                    text(
                        "SET LOCAL statement_timeout = "
                        f"{self.settings.query_timeout_seconds * 1000}"
                    )
                )
                result = connection.execute(text(bounded_sql))
                columns = list(result.keys())

                running_size_bytes = len(
                    json.dumps({"columns": columns, "rows": []}, default=str).encode("utf-8")
                )
                rows: list[list] = []
                truncated = False
                batch_size = min(100, row_limit + 1)

                while True:
                    batch = result.fetchmany(batch_size)
                    if not batch:
                        break
                    for row in batch:
                        if len(rows) >= row_limit:
                            truncated = True
                            break
                        serialized_row = list(row)
                        row_size = len(json.dumps(serialized_row, default=str).encode("utf-8"))
                        if running_size_bytes + row_size > max_size_bytes:
                            raise ValueError(
                                f"Result set exceeds {self.settings.max_result_size_mb} MB limit"
                            )
                        running_size_bytes += row_size
                        rows.append(serialized_row)
                    if truncated:
                        break
        except ValueError:
            raise
        except SQLAlchemyError as error:
            raise ValueError("Read-only query execution failed") from error

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            execution_time_ms=elapsed_ms,
            truncated=truncated,
        )
