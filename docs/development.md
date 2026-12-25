# Development and database setup

## Project scope and prerequisites

Phase 1 provides the Python package and configuration foundation, SQLite
database and explicit Alembic migrations, persistent job lifecycle, and an
independent worker runner. Python 3.12 is the development interpreter and
Python 3.11 is the minimum supported version; CI is configured to validate
both. Use Git and
Python 3.11 or 3.12 on Windows, macOS, or Linux.

The Streamlit dashboard, company/source management, company news ingestion,
and business-specific handlers are not implemented. The worker requires an
application to register handlers. PostgreSQL paths exist but have not been
integration-tested, so PostgreSQL compatibility is not validated.

## Clean installation

From a fresh checkout, create and activate a virtual environment. On Windows
PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On macOS or Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

The `dev` extra includes pytest, pytest-cov, Ruff, and Mypy. PostgreSQL users
also need the optional psycopg v3 driver:

```powershell
python -m pip install -e ".[postgres]"
```

Installing that driver does not mean PostgreSQL compatibility has been
validated.

## Configuration

Settings use the `TECHPULSE_` environment-variable prefix and do not load
`.env` files. Set values in the process environment or deployment secret
store; never put credentials in source control. The default database URL is
`sqlite:///data/techpulse.db`. Supported URL forms are `sqlite://`,
`sqlite+pysqlite://`, and `postgresql+psycopg://...` (with host and database
name for PostgreSQL).

| Variable | Default | Purpose |
|---|---:|---|
| `TECHPULSE_ENVIRONMENT` | `development` | `development`, `test`, or `production` |
| `TECHPULSE_DATABASE_URL` | `sqlite:///data/techpulse.db` | Database connection URL |
| `TECHPULSE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |
| `TECHPULSE_DATABASE_BUSY_TIMEOUT_MS` | `5000` | Bounded SQLite lock wait |
| `TECHPULSE_WORKER_ID` | host and process ID | Optional stable operator-chosen worker identity |
| `TECHPULSE_WORKER_POLL_SECONDS` | `2` | Idle polling interval |
| `TECHPULSE_WORKER_LEASE_SECONDS` | `60` | Lease duration |
| `TECHPULSE_WORKER_LEASE_RENEWAL_SECONDS` | `20` | Heartbeat renewal interval |
| `TECHPULSE_WORKER_LEASE_SAFETY_MARGIN_SECONDS` | `10` | Required gap before lease expiry |
| `TECHPULSE_WORKER_MAX_ATTEMPTS` | `5` | Maximum job attempts |
| `TECHPULSE_WORKER_INITIAL_RETRY_SECONDS` | `5` | Initial retry delay |
| `TECHPULSE_WORKER_MAX_RETRY_SECONDS` | `300` | Retry delay cap |
| `TECHPULSE_WORKER_SHUTDOWN_TIMEOUT_SECONDS` | `30` | Graceful shutdown wait bound |

All numeric settings are validated. Renewal interval plus safety margin must
remain shorter than the lease duration.
`TECHPULSE_WORKER_MAX_ATTEMPTS` is available to the application that enqueues
jobs; the worker runner respects each job's persisted maximum and does not
override it.

## Database initialization and migrations

Application startup does not create tables. The default SQLite directory is
ignored by Git, so create it on a fresh checkout before migrating.

```powershell
New-Item -ItemType Directory -Force data
alembic upgrade head
alembic current
alembic history
```

For macOS or Linux, use `mkdir -p data` before `alembic upgrade head`.
Alembic uses `TECHPULSE_DATABASE_URL` when set; otherwise it uses the URL in
`alembic.ini`, which is the same default SQLite database. Use a temporary
database URL for migration experiments, never the application database.

Inspect the current revision with `alembic current`; downgrade one revision
with `alembic downgrade -1`. Revision `20261224_0001` is the empty baseline;
revisions `20261224_0002` and `20261224_0003` create the job tables and allow
explicit `safe_retry` recovery classification. Downgrading past `20261224_0003`
fails while any job uses `safe_retry`; downgrading past `20261224_0002` drops
both job tables and permanently deletes persisted `BackgroundJob` and
`JobAttempt` records. Back up or export this history before an operational
downgrade. Do not downgrade a database containing operational job history
without an explicit backup and data-loss decision.

Job payloads use a safe JSON contract: objects with string keys, arrays, and
finite JSON scalar values only. Arbitrary Python objects and credential-like
fields/formats are rejected before persistence, and validation errors do not
include the rejected contents. Never place secret values in an unlabelled
string; use a `ConfigurationReference("TECHPULSE_SETTING_NAME")` to store a
setting name without storing its value. Configuration references are persisted
as tagged JSON objects and are not resolved by the enqueue service. The
validator rejects common secret representations, but callers remain
responsible for treating all ordinary string values as non-secret data.

## Running the independent worker

The worker runs independently of Streamlit, but there is no bundled command
because this phase has no business-specific handler registrations. An
application entry point must create a typed mapping from its supported job
type strings to handlers and call `run_worker_process(handlers)`, then start
that entry point with `python path/to/your_worker_entrypoint.py`. A handler
receives a claimed `JobExecution` and `JobHandlerContext`; it must cooperate
with `context.stop_requested` during shutdown and `context.lease_lost` if
renewal loses ownership. Synchronous handlers cannot be forcibly stopped
safely by Python. The runner keeps database transactions out of handler work,
renews the lease on a heartbeat thread, and fences lifecycle updates by the
current lease. Ctrl+C or SIGTERM stops new claims and requests a cooperative
handler stop; an interrupted handler's active attempt is left for lease
recovery.

Set `TECHPULSE_WORKER_ID` to choose an operator-managed identity. When unset,
the process uses host name plus process ID. Poll, lease, renewal, retry, and
shutdown settings are listed above. A process interruption leaves unfinished
work leased; expired-lease recovery is an explicit application use case and
is not scheduled automatically by this worker runner. Recovery must be
invoked by the owning application/operations integration. This preserves
attempt history and does not mark interrupted work successful.

Eligible jobs move through `pending` or `retry_scheduled` to `running` when
claimed; each claim creates a numbered attempt. The runner renews the same
lease token every 20 seconds for a 60-second lease. Renewal is fenced by job,
worker, and token, and is rejected after expiry or when cancellation is
requested. Successful, permanent-failure, retryable-failure, and cooperative
cancellation outcomes are recorded against both the job and its active
attempt. Retryable failures use bounded exponential backoff with equal jitter,
starting at 5 seconds and capped at 300 seconds.

Expired leases are recovered by the explicit `RecoverExpiredLease` application
use case. Only a job explicitly classified `safe_retry`, with attempts
remaining and no cancellation request, is automatically scheduled again.
Unclassified (`none`) or reconciliation cases become `failed` with a
`reconciliation_required` attempt and `reconcile` disposition; explicit
`manual_intervention` remains classified for operator action. An outstanding
cancellation also becomes reconciliation-required because the interrupted
handler did not acknowledge reaching a safe point. Exhausted safe retries
become terminal `failed` jobs. The worker runner does not schedule this
recovery use case itself; the application integrating the runner must arrange
for recovery to be invoked.

The job lifecycle repository implements atomic claim and attempt creation,
lease renewal, success/permanent/retryable failure, and expired-lease recovery
for SQLite. PostgreSQL paths are implemented but require integration testing
against an actual PostgreSQL service before compatibility is validated.

## Tests and quality checks

Run the full suite and report coverage locally:

```powershell
pytest --cov=techpulse --cov-report=term-missing
```

Run the quality checks:

```powershell
ruff format --check .
ruff check .
mypy src tests
```

The GitHub Actions workflow runs these checks and the coverage-reporting test
command with Python 3.11 and 3.12. SQLite migration and lifecycle tests use
temporary databases. PostgreSQL is not included in CI and has not been
integration-tested.
