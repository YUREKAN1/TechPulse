"""Validated application settings loaded from the environment."""

from __future__ import annotations

from math import isfinite
from typing import Literal, TypeAlias
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DatabaseUrl: TypeAlias = SecretStr
EnvironmentMode = Literal["development", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    """Centralized settings. Values are read from ``TECHPULSE_`` variables."""

    model_config = SettingsConfigDict(
        env_prefix="TECHPULSE_",
        case_sensitive=False,
        env_file=None,
        extra="ignore",
        validate_default=True,
    )

    environment: EnvironmentMode = "development"
    database_url: DatabaseUrl = SecretStr("sqlite:///data/techpulse.db")
    log_level: LogLevel = "INFO"
    database_busy_timeout_ms: int = 5_000
    worker_lease_seconds: int = 60
    worker_lease_renewal_seconds: int = 20
    worker_lease_safety_margin_seconds: int = 10
    worker_poll_seconds: float = 2.0
    worker_id: str | None = None
    worker_max_attempts: int = 5
    worker_initial_retry_seconds: float = 5.0
    worker_max_retry_seconds: float = 300.0
    worker_shutdown_timeout_seconds: float = 30.0

    @field_validator("database_url", mode="before")
    @classmethod
    def validate_database_url(cls, value: object) -> SecretStr:
        """Accept only explicitly supported database URL schemes."""
        if isinstance(value, SecretStr):
            raw_value = value.get_secret_value()
        elif isinstance(value, str):
            raw_value = value
        else:
            raise ValueError("database URL must be a string")

        parsed = urlsplit(raw_value)
        valid_sqlite = parsed.scheme in {"sqlite", "sqlite+pysqlite"} and (
            bool(parsed.path) or raw_value.endswith("://")
        )
        valid_postgres = parsed.scheme == "postgresql+psycopg" and bool(
            parsed.hostname and parsed.path.strip("/")
        )
        if not (valid_sqlite or valid_postgres):
            raise ValueError(
                "database URL must use one of: sqlite://, sqlite+pysqlite://, "
                "or postgresql+psycopg://; PostgreSQL URLs must include a host "
                "and database path"
            )
        return SecretStr(raw_value)

    @field_validator(
        "database_busy_timeout_ms",
        "worker_lease_seconds",
        "worker_lease_renewal_seconds",
        "worker_lease_safety_margin_seconds",
        "worker_max_attempts",
    )
    @classmethod
    def validate_positive_integer(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("value must be greater than zero")
        return value

    @field_validator(
        "worker_poll_seconds",
        "worker_initial_retry_seconds",
        "worker_max_retry_seconds",
        "worker_shutdown_timeout_seconds",
    )
    @classmethod
    def validate_positive_number(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("value must be finite and greater than zero")
        return value

    @field_validator("worker_id")
    @classmethod
    def validate_worker_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or len(normalized) > 200:
            raise ValueError("worker_id must contain 1 to 200 characters")
        return normalized

    @model_validator(mode="after")
    def validate_worker_intervals(self) -> Settings:
        if (
            self.worker_lease_renewal_seconds + self.worker_lease_safety_margin_seconds
            >= self.worker_lease_seconds
        ):
            raise ValueError(
                "lease renewal interval plus safety margin must be shorter than lease duration"
            )
        if self.worker_max_retry_seconds < self.worker_initial_retry_seconds:
            raise ValueError("maximum retry delay must be at least the initial retry delay")
        return self
