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
    # Use pg_catalog for PK/FK metadata so least-privilege SELECT-only roles can inspect them.
    columns_query = text(
        """
        SELECT
            c.column_name,
            c.data_type,
            c.is_nullable,
            EXISTS (
                SELECT 1
                FROM pg_constraint con
                JOIN pg_class cls ON cls.oid = con.conrelid
                JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
                JOIN pg_attribute att
                  ON att.attrelid = cls.oid
                 AND att.attnum = ANY(con.conkey)
                WHERE con.contype = 'p'
                  AND nsp.nspname = c.table_schema
                  AND cls.relname = c.table_name
                  AND att.attname = c.column_name
            ) AS is_primary_key
        FROM information_schema.columns c
        WHERE c.table_schema = :schema_name AND c.table_name = :table_name
        ORDER BY c.ordinal_position
        """
    )

    fk_query = text(
        """
        SELECT
            att.attname AS column_name,
            fcls.relname AS foreign_table,
            fatt.attname AS foreign_column
        FROM pg_constraint con
        JOIN pg_class cls ON cls.oid = con.conrelid
        JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
        JOIN unnest(con.conkey, con.confkey)
             WITH ORDINALITY AS cols(con_attnum, conf_attnum, ord)
          ON TRUE
        JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = cols.con_attnum
        JOIN pg_class fcls ON fcls.oid = con.confrelid
        JOIN pg_attribute fatt ON fatt.attrelid = fcls.oid AND fatt.attnum = cols.conf_attnum
        WHERE con.contype = 'f'
          AND nsp.nspname = :schema_name
          AND cls.relname = :table_name
        ORDER BY att.attname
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
            cls.relname AS source_table,
            att.attname AS source_column,
            fcls.relname AS target_table,
            fatt.attname AS target_column
        FROM pg_constraint con
        JOIN pg_class cls ON cls.oid = con.conrelid
        JOIN pg_namespace nsp ON nsp.oid = cls.relnamespace
        JOIN unnest(con.conkey, con.confkey)
             WITH ORDINALITY AS cols(con_attnum, conf_attnum, ord)
          ON TRUE
        JOIN pg_attribute att ON att.attrelid = cls.oid AND att.attnum = cols.con_attnum
        JOIN pg_class fcls ON fcls.oid = con.confrelid
        JOIN pg_attribute fatt ON fatt.attrelid = fcls.oid AND fatt.attnum = cols.conf_attnum
        WHERE con.contype = 'f'
          AND nsp.nspname = :schema_name
        ORDER BY source_table, source_column
        """
    )
    with engine.begin() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(query, {"schema_name": schema}).fetchall()
    return [dict(row._mapping) for row in rows]
