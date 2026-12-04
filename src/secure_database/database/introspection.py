"""Read-only PostgreSQL schema introspection helpers."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine


def list_tables(engine: Engine, schema: str = "public") -> list[str]:
    """Return sorted base table names in the given schema."""
    query = text(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = :schema_name AND table_type = 'BASE TABLE'
        ORDER BY table_name
        """
    )
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(query, {"schema_name": schema}).fetchall()
    return [row[0] for row in rows]


def describe_table(engine: Engine, table_name: str, schema: str = "public") -> dict:
    """Return columns, primary keys, and foreign keys for a single table."""
    columns_query = text(
        """
        SELECT
            c.column_name,
            c.data_type,
            c.is_nullable,
            EXISTS (
                SELECT 1
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                    ON tc.constraint_name = kcu.constraint_name
                   AND tc.table_schema = kcu.table_schema
                WHERE tc.table_schema = c.table_schema
                  AND tc.table_name = c.table_name
                  AND tc.constraint_type = 'PRIMARY KEY'
                  AND kcu.column_name = c.column_name
            ) AS is_primary_key
        FROM information_schema.columns c
        WHERE c.table_schema = :schema_name AND c.table_name = :table_name
        ORDER BY c.ordinal_position
        """
    )

    fk_query = text(
        """
        SELECT
            kcu.column_name,
            ccu.table_name AS foreign_table,
            ccu.column_name AS foreign_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name
         AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND tc.table_schema = :schema_name
          AND tc.table_name = :table_name
        ORDER BY kcu.column_name
        """
    )

    params = {"schema_name": schema, "table_name": table_name}
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        columns = [dict(row._mapping) for row in connection.execute(columns_query, params)]
        foreign_keys = [dict(row._mapping) for row in connection.execute(fk_query, params)]

    return {
        "schema": schema,
        "table_name": table_name,
        "columns": columns,
        "foreign_keys": foreign_keys,
    }


def get_relationships(engine: Engine, schema: str = "public") -> list[dict]:
    """Return all foreign-key relationships within the given schema."""
    query = text(
        """
        SELECT
            tc.table_name AS source_table,
            kcu.column_name AS source_column,
            ccu.table_name AS target_table,
            ccu.column_name AS target_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name
         AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND tc.table_schema = :schema_name
        ORDER BY source_table, source_column
        """
    )
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(query, {"schema_name": schema}).fetchall()
    return [dict(row._mapping) for row in rows]
