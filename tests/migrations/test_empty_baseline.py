from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_fresh_sqlite_upgrade_creates_only_alembic_version(tmp_path: Path) -> None:
    database_path = tmp_path / "fresh.db"
    config = Config("alembic.ini")
    database_url = f"sqlite:///{database_path.as_posix()}"
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["database_url"] = database_url

    command.upgrade(config, "20261224_0001")

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()


def test_job_migration_upgrade_and_downgrade(tmp_path: Path) -> None:
    database_path = tmp_path / "jobs.db"
    config = Config("alembic.ini")
    database_url = f"sqlite:///{database_path.as_posix()}"
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["database_url"] = database_url

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    try:
        database = inspect(engine)
        assert set(database.get_table_names()) == {
            "alembic_version",
            "background_jobs",
            "job_attempts",
        }
        checks = {
            constraint["name"] for constraint in database.get_check_constraints("background_jobs")
        }
        assert "ck_background_jobs_job_type_max_length" in checks
        assert "ck_background_jobs_idempotency_key_max_length" in checks
        assert "ck_background_jobs_recovery_disposition_valid" in checks
        assert "ck_background_jobs_attempt_count_within_limit" in checks
        attempt_checks = {
            constraint["name"] for constraint in database.get_check_constraints("job_attempts")
        }
        assert "ck_job_attempts_attempt_number_positive" in attempt_checks
        assert database.get_foreign_keys("job_attempts")[0]["referred_table"] == "background_jobs"
    finally:
        engine.dispose()

    command.downgrade(config, "20261224_0001")
    engine = create_engine(database_url)
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()
