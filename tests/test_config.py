import pytest
from pydantic import ValidationError

from secure_database.config import Settings

VALID_PG_URL = "postgresql+psycopg://session_user:secret@127.0.0.1:15433/mcp_sessions"
VALID_SECRET = "a-strict-32-plus-character-secret-key"


@pytest.fixture(autouse=True)
def _clear_session_env(monkeypatch):
    monkeypatch.delenv("SESSION_DATABASE_URL", raising=False)
    monkeypatch.delenv("SESSION_ENCRYPTION_SECRET", raising=False)


def test_missing_session_database_url_fails_closed():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, session_encryption_secret=VALID_SECRET)


def test_non_postgres_session_database_url_fails_closed():
    with pytest.raises(ValidationError, match="PostgreSQL URL"):
        Settings(
            _env_file=None,
            session_database_url="sqlite:///./control.db",
            session_encryption_secret=VALID_SECRET,
        )


def test_missing_or_short_encryption_secret_fails_closed():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, session_database_url=VALID_PG_URL)

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            session_database_url=VALID_PG_URL,
            session_encryption_secret="too-short",
        )


def test_valid_strict_settings_load():
    settings = Settings(
        _env_file=None,
        session_database_url=VALID_PG_URL,
        session_encryption_secret=VALID_SECRET,
    )

    assert settings.session_database_url == VALID_PG_URL
    assert settings.session_encryption_secret.get_secret_value() == VALID_SECRET
