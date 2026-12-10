"""Apply pending revisions using an explicitly configured owner connection."""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.config import MigrationSettings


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


def main() -> int:
    try:
        upgrade_database(MigrationSettings())
    except Exception as error:
        code = getattr(getattr(error, "orig", None), "sqlstate", None)
        print(f"Alembic upgrade failed ({type(error).__name__}, SQLSTATE={code})", file=sys.stderr)
        return 1
    print("Alembic upgrade to head completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
