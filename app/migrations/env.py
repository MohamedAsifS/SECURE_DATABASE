"""Alembic environment shared by the CLI and application startup."""

from alembic import context
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.config import MigrationSettings

config = context.config


def run_migrations(connection):
    # Serialize startup across workers using the same transaction and connection.
    connection.execute(text("SET LOCAL lock_timeout = '60s'"))
    connection.execute(text("SELECT pg_advisory_xact_lock(782461239)"))
    connection.execute(text("CREATE SCHEMA IF NOT EXISTS private"))
    context.configure(connection=connection, target_metadata=None, version_table_schema="private")
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url="postgresql+psycopg://", literal_binds=True, version_table_schema="private"
    )
    with context.begin_transaction():
        context.execute("CREATE SCHEMA IF NOT EXISTS private")
        context.run_migrations()
else:
    connection = config.attributes.get("connection")
    if connection is not None:
        run_migrations(connection)
    else:
        engine = create_engine(
            MigrationSettings().migration_database_url.get_secret_value(),
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"connect_timeout": 10, "prepare_threshold": None},
        )
        try:
            with engine.begin() as connection:
                run_migrations(connection)
        finally:
            engine.dispose()
