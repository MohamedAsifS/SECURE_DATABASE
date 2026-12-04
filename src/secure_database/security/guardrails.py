"""Layer 2 & 3 security: PostgreSQL read-only transaction and resource guardrails."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from secure_database.config import Settings, get_settings
from secure_database.security.sql_validator import SQLReadOnlyValidator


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
            "SELECT * FROM "
            f"({validated.normalized_sql}) AS mcp_read_query "
            f"LIMIT {row_limit + 1}"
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
