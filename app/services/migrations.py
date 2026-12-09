"""Apply pending revisions using an explicitly configured owner connection."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
    return config


def upgrade_database(settings) -> None:
    engine = create_engine(
        settings.migration_database_url.get_secret_value(),
        poolclass=NullPool,
        connect_args={"connect_timeout": 10, "prepare_threshold": None},
        hide_parameters=True,
    )
    try:
        with engine.begin() as connection:
            config = migration_config()
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    finally:
        engine.dispose()
