"""Layer 1 security: AST-level PostgreSQL read-only query validation via sqlglot."""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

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
