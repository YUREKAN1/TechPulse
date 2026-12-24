"""Database engine creation and SQLite connection configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url

from techpulse.config import Settings


def create_database_engine(settings: Settings, **engine_options: Any) -> Engine:
    """Create an engine without connecting or creating application tables."""
    url_text = settings.database_url.get_secret_value()
    url = make_url(url_text)
    options: dict[str, Any] = {"pool_pre_ping": True, **engine_options}

    if url.get_backend_name() == "sqlite":
        database = url.database
        is_memory = database in {None, "", ":memory:"} or url.query.get("mode") == "memory"
        if database and database != ":memory:" and url.query.get("mode") != "memory":
            if not url_text.startswith("sqlite:///") and not url_text.startswith(
                "sqlite+pysqlite:///"
            ):
                raise ValueError("SQLite database must use a local file or in-memory URL")
            Path(database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        options["connect_args"] = {
            **options.get("connect_args", {}),
            "timeout": settings.database_busy_timeout_ms / 1000,
        }

        engine = create_engine(url, **options)

        @event.listens_for(engine, "connect")
        def configure_sqlite_connection(connection: Any, _: Any) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={settings.database_busy_timeout_ms}")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        return engine

    return create_engine(url, **options)
