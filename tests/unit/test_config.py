from typing import Any, cast

import pytest
from pydantic import SecretStr, ValidationError

from techpulse.config import Settings


def test_settings_have_safe_defaults() -> None:
    settings = Settings()

    assert settings.environment == "development"
    assert settings.database_url == SecretStr("sqlite:///data/techpulse.db")
    assert settings.log_level == "INFO"
    assert settings.database_busy_timeout_ms > 0
    assert settings.worker_lease_seconds == 60
    assert settings.worker_lease_renewal_seconds == 20
    assert settings.worker_lease_safety_margin_seconds == 10
    assert settings.worker_id is None


def test_settings_load_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TECHPULSE_ENVIRONMENT", "test")
    monkeypatch.setenv(
        "TECHPULSE_DATABASE_URL", "postgresql+psycopg://user:secret@localhost/testdb"
    )
    monkeypatch.setenv("TECHPULSE_WORKER_MAX_ATTEMPTS", "7")
    monkeypatch.setenv("TECHPULSE_WORKER_ID", "worker-test-1")

    settings = Settings()

    assert settings.environment == "test"
    assert settings.database_url.get_secret_value().endswith("/testdb")
    assert settings.worker_max_attempts == 7
    assert settings.worker_id == "worker-test-1"


def test_settings_do_not_load_dotenv_files() -> None:
    assert Settings.model_config["env_file"] is None


@pytest.mark.parametrize(
    "url",
    [
        "sqlite://",
        "sqlite+pysqlite://",
        "postgresql+psycopg://user:secret@localhost/testdb",
    ],
)
def test_settings_accept_supported_database_urls(url: str) -> None:
    settings = Settings(database_url=url)  # type: ignore[arg-type]

    assert settings.database_url.get_secret_value() == url


@pytest.mark.parametrize(
    "url",
    [
        "mysql://localhost/db",
        "postgresql://user:secret@localhost/testdb",
        "not-a-url",
    ],
)
def test_settings_reject_unsupported_database_urls(url: str) -> None:
    with pytest.raises(ValidationError, match=r"sqlite://.*postgresql\+psycopg://"):
        Settings(database_url=url)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("database_busy_timeout_ms", 0),
        ("worker_lease_seconds", -1),
        ("worker_poll_seconds", 0),
        ("worker_max_attempts", 0),
        ("worker_max_retry_seconds", 2),
        ("worker_poll_seconds", float("nan")),
        ("worker_lease_renewal_seconds", 60),
        ("worker_lease_renewal_seconds", 50),
        ("worker_lease_safety_margin_seconds", 0),
        ("worker_id", " "),
        ("worker_id", "w" * 201),
    ],
)
def test_settings_reject_invalid_numeric_values(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        cast(Any, Settings)(**{field: value})


def test_settings_representation_masks_database_credentials() -> None:
    settings = Settings(database_url="postgresql+psycopg://user:very-secret@localhost/db")  # type: ignore[arg-type]

    assert "very-secret" not in repr(settings)
    assert "user:very-secret" not in str(settings)
