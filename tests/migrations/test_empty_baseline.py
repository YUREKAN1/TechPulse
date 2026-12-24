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

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()
