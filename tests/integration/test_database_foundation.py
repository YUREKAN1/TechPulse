from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import inspect, text

from techpulse.config import Settings
from techpulse.infrastructure.database.engine import create_database_engine
from techpulse.infrastructure.database.session import create_session_factory
from techpulse.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork


def test_sqlite_connections_enable_foreign_keys_timeout_and_wal(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "test.db"
    settings = Settings(database_url=SecretStr(f"sqlite:///{path.as_posix()}"))
    engine = create_database_engine(settings)
    try:
        with engine.connect() as first, engine.connect() as second:
            for connection in (first, second):
                assert connection.scalar(text("PRAGMA foreign_keys")) == 1
                assert (
                    connection.scalar(text("PRAGMA busy_timeout"))
                    == settings.database_busy_timeout_ms
                )
                assert connection.scalar(text("PRAGMA journal_mode")) == "wal"
    finally:
        engine.dispose()


def test_memory_sqlite_does_not_enable_wal() -> None:
    engine = create_database_engine(Settings(database_url=SecretStr("sqlite://")))
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            assert connection.scalar(text("PRAGMA journal_mode")) == "memory"
    finally:
        engine.dispose()


def test_unit_of_work_commits_and_rolls_back(tmp_path: Path) -> None:
    engine = create_database_engine(
        Settings(database_url=SecretStr(f"sqlite:///{tmp_path / 'uow.db'}"))
    )
    sessions = create_session_factory(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE values_table (value INTEGER NOT NULL)"))
    try:
        unit = SqlAlchemyUnitOfWork(sessions)
        with unit:
            assert unit.session is not None
            unit.session.execute(text("INSERT INTO values_table VALUES (1)"))
        assert unit.session is None
        with pytest.raises(RuntimeError):
            with SqlAlchemyUnitOfWork(sessions) as failed:
                assert failed.session is not None
                failed.session.execute(text("INSERT INTO values_table VALUES (2)"))
                raise RuntimeError("rollback")
        with sessions() as session:
            assert session.scalar(text("SELECT COUNT(*) FROM values_table")) == 1
    finally:
        engine.dispose()


def test_engine_creation_does_not_create_schema(tmp_path: Path) -> None:
    path = tmp_path / "startup.db"
    engine = create_database_engine(Settings(database_url=SecretStr(f"sqlite:///{path}")))
    try:
        assert not path.exists()
        with engine.connect() as connection:
            assert inspect(connection).get_table_names() == []
    finally:
        engine.dispose()
