from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

PREVIOUS_REVISION = "20261224_0002"
NEW_REVISION = "20261224_0003"


def migration_config(database_path: Path) -> Config:
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["database_url"] = database_url
    return config


def insert_job(engine: Engine, *, recovery_disposition: str = "none") -> UUID:
    job_id = uuid4()
    now = datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO background_jobs "
                "(id, job_type, status, payload, created_at, scheduled_at, "
                "next_available_at, attempt_count, max_attempts, recovery_disposition) "
                "VALUES (:id, 'migration.test', 'pending', '{}', :now, :now, "
                ":now, 0, 3, :disposition)"
            ),
            {"id": str(job_id), "now": now, "disposition": recovery_disposition},
        )
    return job_id


def test_fresh_upgrade_allows_safe_retry_and_preserves_schema_objects(tmp_path: Path) -> None:
    database_path = tmp_path / "fresh-safe-retry.db"
    config = migration_config(database_path)

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        database = inspect(engine)
        checks = {
            constraint["name"]: constraint["sqltext"]
            for constraint in database.get_check_constraints("background_jobs")
        }
        assert "'safe_retry'" in checks["ck_background_jobs_recovery_disposition_valid"]
        assert database.get_indexes("background_jobs")
        assert database.get_foreign_keys("job_attempts")[0]["referred_table"] == "background_jobs"
        job_id = insert_job(engine, recovery_disposition="safe_retry")
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT recovery_disposition FROM background_jobs WHERE id=:id"),
                    {"id": str(job_id)},
                ).scalar_one()
                == "safe_retry"
            )
    finally:
        engine.dispose()


def test_upgrade_from_previous_revision_preserves_existing_job_and_attempt(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "preserve-safe-retry.db"
    config = migration_config(database_path)
    command.upgrade(config, PREVIOUS_REVISION)
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    job_id = insert_job(engine)
    attempt_id = uuid4()
    started_at = datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO job_attempts "
                "(id, job_id, attempt_number, started_at, outcome) "
                "VALUES (:id, :job_id, 1, :started_at, 'running')"
            ),
            {"id": str(attempt_id), "job_id": str(job_id), "started_at": started_at},
        )

    try:
        command.upgrade(config, NEW_REVISION)
        with engine.connect() as connection:
            job = connection.execute(
                text(
                    "SELECT job_type, recovery_disposition, attempt_count "
                    "FROM background_jobs WHERE id=:id"
                ),
                {"id": str(job_id)},
            ).one()
            attempt = connection.execute(
                text("SELECT id, job_id, attempt_number, outcome FROM job_attempts WHERE id=:id"),
                {"id": str(attempt_id)},
            ).one()
        assert job == ("migration.test", "none", 0)
        assert attempt == (str(attempt_id), str(job_id), 1, "running")
        assert set(inspect(engine).get_table_names()) == {
            "alembic_version",
            "background_jobs",
            "job_attempts",
        }
        assert {index["name"] for index in inspect(engine).get_indexes("background_jobs")} >= {
            "uq_background_jobs_type_idempotency",
            "ix_background_jobs_eligibility",
        }
        assert {
            constraint["name"]
            for constraint in inspect(engine).get_check_constraints("background_jobs")
        } >= {
            "ck_background_jobs_job_type_nonempty",
            "ck_background_jobs_job_type_max_length",
            "ck_background_jobs_idempotency_key_nonempty",
            "ck_background_jobs_idempotency_key_max_length",
            "ck_background_jobs_status_valid",
            "ck_background_jobs_max_attempts_positive",
            "ck_background_jobs_attempt_count_nonnegative",
            "ck_background_jobs_attempt_count_within_limit",
            "ck_background_jobs_lease_matches_running_status",
        }
        assert inspect(engine).get_foreign_keys("job_attempts")[0]["referred_table"] == (
            "background_jobs"
        )
    finally:
        engine.dispose()


def test_downgrade_refuses_to_discard_safe_retry_rows(tmp_path: Path) -> None:
    database_path = tmp_path / "blocked-downgrade.db"
    config = migration_config(database_path)
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    job_id = insert_job(engine, recovery_disposition="safe_retry")
    try:
        with pytest.raises(RuntimeError, match="cannot downgrade.*safe_retry"):
            command.downgrade(config, PREVIOUS_REVISION)

        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT recovery_disposition FROM background_jobs WHERE id=:id"),
                    {"id": str(job_id)},
                ).scalar_one()
                == "safe_retry"
            )
            assert (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == NEW_REVISION
            )
    finally:
        engine.dispose()


def test_downgrade_without_safe_retry_preserves_data_and_restores_old_constraint(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "allowed-downgrade.db"
    config = migration_config(database_path)
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    job_id = insert_job(engine, recovery_disposition="manual_intervention")
    try:
        command.downgrade(config, PREVIOUS_REVISION)
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT recovery_disposition FROM background_jobs WHERE id=:id"),
                    {"id": str(job_id)},
                ).scalar_one()
                == "manual_intervention"
            )
            assert (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == PREVIOUS_REVISION
            )

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE background_jobs SET recovery_disposition='safe_retry' WHERE id=:id"
                    ),
                    {"id": str(job_id)},
                )
        checks = {
            constraint["name"]: constraint["sqltext"]
            for constraint in inspect(engine).get_check_constraints("background_jobs")
        }
        assert "'safe_retry'" not in checks["ck_background_jobs_recovery_disposition_valid"]
    finally:
        engine.dispose()
