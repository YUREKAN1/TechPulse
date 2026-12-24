# Development and database setup

Use Python 3.12 for development (Python 3.11 is the minimum supported
version). Install the project and development tools with
`python -m pip install -e ".[dev]"`. PostgreSQL users also install the
optional driver with `python -m pip install -e ".[postgres]"`.

The default database URL is `sqlite:///data/techpulse.db`. Override it with
`TECHPULSE_DATABASE_URL`. Supported forms are `sqlite://`,
`sqlite+pysqlite://`, and `postgresql+psycopg://...`. Settings do not load
`.env` files. Keep credentials in environment variables or a deployment
secret store.

Application startup does not create tables. Apply the baseline explicitly:

```powershell
alembic upgrade head
```

Inspect the current revision with `alembic current`; downgrade one revision
with `alembic downgrade -1`. The baseline currently creates no application
tables. PostgreSQL compatibility is not validated until database tests run
successfully against PostgreSQL.

Run tests and quality checks with `pytest`, `ruff format --check .`,
`ruff check .`, and `mypy src tests`.
