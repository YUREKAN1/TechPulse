"""Explicit integration coverage against the disposable PostgreSQL CI service."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, delete, inspect, select, text, update
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from techpulse.application.job_lifecycle import (
    AcknowledgeJobCancellation,
    ClaimJob,
    CompleteJobSuccessfully,
    JobExecution,
    JobLifecycleUnitOfWork,
    RecordPermanentFailure,
    RecordRetryableFailure,
    RecoverExpiredLease,
    RenewJobLease,
    RequestJobCancellation,
    StaleLeaseError,
)
from techpulse.application.jobs import EnqueueJob, EnqueueUnitOfWork
from techpulse.domain.job_retry import RetryPolicy
from techpulse.domain.jobs import AttemptOutcome, JobStatus
from techpulse.infrastructure.database.models.jobs import BackgroundJobRecord, JobAttemptRecord
from techpulse.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

POSTGRES_HEAD = "20261224_0003"


@pytest.fixture(scope="session")
def postgres_engine() -> Iterator[Engine]:
    url = os.environ.get("TECHPULSE_TEST_POSTGRES_URL")
    if not url:
        pytest.fail("TECHPULSE_TEST_POSTGRES_URL is required for PostgreSQL integration tests")
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.fail("TECHPULSE_TEST_POSTGRES_URL must use PostgreSQL")
    database_name = engine.url.database
    if database_name != "techpulse" or engine.url.host not in {"localhost", "127.0.0.1"}:
        engine.dispose()
        pytest.fail("PostgreSQL tests may only use the local disposable CI 'techpulse' database")
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    with engine.connect() as connection:
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
    if revision != POSTGRES_HEAD:
        engine.dispose()
        pytest.fail(f"Alembic reached {revision!r}; expected {POSTGRES_HEAD!r}")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def postgres_sessions(postgres_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(postgres_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean_postgres_tables(postgres_sessions: sessionmaker[Session]) -> None:
    with postgres_sessions.begin() as session:
        session.execute(delete(JobAttemptRecord))
        session.execute(delete(BackgroundJobRecord))


def service_factory(
    sessions: sessionmaker[Session],
) -> Callable[[], JobLifecycleUnitOfWork]:
    def make_uow() -> JobLifecycleUnitOfWork:
        return cast(JobLifecycleUnitOfWork, SqlAlchemyUnitOfWork(sessions))

    return make_uow


def services(
    sessions: sessionmaker[Session], *, lease_seconds: float = 30
) -> tuple[EnqueueJob, ClaimJob, Callable[[], JobLifecycleUnitOfWork]]:
    factory = service_factory(sessions)
    enqueue_factory = cast(Callable[[], EnqueueUnitOfWork], factory)
    return (
        EnqueueJob(enqueue_factory),
        ClaimJob(factory, lease_seconds=lease_seconds),
        factory,
    )


def claim_running(
    sessions: sessionmaker[Session], *, lease_seconds: float = 30
) -> tuple[JobExecution, Callable[[], JobLifecycleUnitOfWork]]:
    enqueue, claim, factory = services(sessions, lease_seconds=lease_seconds)
    job = enqueue("postgres.lifecycle", {})
    execution = claim("worker-owner")
    assert execution is not None and execution.job.id == job.id
    return execution, factory


def state(
    sessions: sessionmaker[Session], job_id: UUID
) -> tuple[BackgroundJobRecord, Sequence[JobAttemptRecord]]:
    with sessions() as session:
        job = session.get(BackgroundJobRecord, job_id)
        assert job is not None
        attempts = session.scalars(
            select(JobAttemptRecord)
            .where(JobAttemptRecord.job_id == job_id)
            .order_by(JobAttemptRecord.attempt_number)
        ).all()
        return job, attempts


def test_postgres_migrates_head_and_persists_idempotent_jobs(
    postgres_engine: Engine, postgres_sessions: sessionmaker[Session]
) -> None:
    assert postgres_engine.dialect.name == "postgresql"
    assert {"background_jobs", "job_attempts", "alembic_version"}.issubset(
        inspect(postgres_engine).get_table_names()
    )
    enqueue, _, _ = services(postgres_sessions)
    first = enqueue("postgres.persist", {"value": 1}, idempotency_key="stable")
    assert enqueue("postgres.persist", {"value": 1}, idempotency_key="stable").id == first.id
    with pytest.raises(ValueError):
        enqueue("postgres.persist", {"value": 2}, idempotency_key="stable")
    stored, attempts = state(postgres_sessions, first.id)
    assert stored.payload == {"value": 1} and stored.status == JobStatus.PENDING.value
    assert attempts == []


def test_postgres_safe_retry_migration_preserves_existing_rows(
    postgres_engine: Engine,
) -> None:
    schema = f"tp_migration_{uuid4().hex}"
    with postgres_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    schema_url = postgres_engine.url.set(query={"options": f"-csearch_path={schema}"})
    isolated_engine = create_engine(schema_url, pool_pre_ping=True)
    config = Config("alembic.ini")
    config.attributes["database_url"] = schema_url.render_as_string(hide_password=False)
    job_id = uuid4()
    attempt_id = uuid4()
    try:
        command.upgrade(config, "20261224_0002")
        now = datetime.now(UTC)
        with isolated_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO background_jobs "
                    "(id, job_type, status, payload, created_at, scheduled_at, "
                    "next_available_at, attempt_count, max_attempts, recovery_disposition) "
                    "VALUES (:id, 'migration.preserve', 'pending', '{}', :now, :now, "
                    ":now, 0, 3, 'none')"
                ),
                {"id": job_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO job_attempts "
                    "(id, job_id, attempt_number, started_at, outcome) "
                    "VALUES (:id, :job_id, 1, :now, 'running')"
                ),
                {"id": attempt_id, "job_id": job_id, "now": now},
            )
        command.upgrade(config, "head")
        with isolated_engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version")) == POSTGRES_HEAD
            )
            assert connection.execute(
                text("SELECT job_type, recovery_disposition FROM background_jobs WHERE id=:id"),
                {"id": job_id},
            ).one() == ("migration.preserve", "none")
            assert connection.execute(
                text("SELECT id, job_id, attempt_number, outcome FROM job_attempts WHERE id=:id"),
                {"id": attempt_id},
            ).one() == (attempt_id, job_id, 1, "running")
            connection.execute(
                text("UPDATE background_jobs SET recovery_disposition='safe_retry' WHERE id=:id"),
                {"id": job_id},
            )
    finally:
        isolated_engine.dispose()
        with postgres_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def test_unit_of_work_commits_and_rolls_back(postgres_sessions: sessionmaker[Session]) -> None:
    enqueue, _, _ = services(postgres_sessions)
    job = enqueue("postgres.uow", {})
    with pytest.raises(RuntimeError, match="rollback probe"):
        with SqlAlchemyUnitOfWork(postgres_sessions) as uow:
            assert uow.session is not None
            uow.session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job.id)
                .values(status=JobStatus.FAILED.value)
            )
            raise RuntimeError("rollback probe")
    stored, attempts = state(postgres_sessions, job.id)
    assert stored.status == JobStatus.PENDING.value and attempts == []


def test_skip_locked_claim_skips_locked_job_then_claims_it_after_release(
    postgres_sessions: sessionmaker[Session],
) -> None:
    enqueue, claim, _ = services(postgres_sessions)
    first = enqueue("postgres.locked", {})
    second = enqueue("postgres.locked", {})
    with postgres_sessions() as locker:
        locker.begin()
        locker.execute(
            select(BackgroundJobRecord).where(BackgroundJobRecord.id == first.id).with_for_update()
        ).scalar_one()
        skipped = claim("worker-other")
        assert skipped is not None and skipped.job.id == second.id
        locker.commit()
    after_release = claim("worker-after-release")
    assert after_release is not None and after_release.job.id == first.id
    assert state(postgres_sessions, first.id)[0].attempt_count == 1
    assert state(postgres_sessions, second.id)[0].attempt_count == 1


def test_competing_completions_wait_on_real_row_lock_and_commit_once(
    postgres_engine: Engine, postgres_sessions: sessionmaker[Session]
) -> None:
    execution, factory = claim_running(postgres_sessions)
    token = execution.job.lease_token
    assert token is not None
    complete = CompleteJobSuccessfully(factory)
    outcomes: list[str] = []
    gate = Barrier(3)

    def transition() -> str:
        gate.wait(timeout=10)
        try:
            complete(execution.job.id, "worker-owner", token)
            return "completed"
        except StaleLeaseError:
            return "stale"

    with postgres_sessions.begin() as blocker:
        blocker.execute(
            select(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .with_for_update()
        ).scalar_one()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(transition) for _ in range(2)]
            gate.wait(timeout=10)
            _wait_for_blocked_postgres_sessions(postgres_engine, minimum=2)
            blocker.rollback()
            outcomes = [future.result(timeout=10) for future in futures]
    assert outcomes.count("completed") == 1 and outcomes.count("stale") == 1
    stored, attempts = state(postgres_sessions, execution.job.id)
    assert stored.status == JobStatus.SUCCEEDED.value
    assert len(attempts) == 1 and attempts[0].outcome == AttemptOutcome.SUCCEEDED.value


def _wait_for_blocked_postgres_sessions(engine: Engine, *, minimum: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            blocked = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                )
            )
        if blocked is not None and blocked >= minimum:
            return
    pytest.fail(f"expected {minimum} transactions waiting on PostgreSQL row locks")


def test_lease_renewal_and_invalid_owners_persist_atomically(
    postgres_sessions: sessionmaker[Session],
) -> None:
    execution, factory = claim_running(postgres_sessions)
    token = execution.job.lease_token
    assert token is not None
    renew = RenewJobLease(factory, lease_seconds=90)
    before, attempts_before = state(postgres_sessions, execution.job.id)
    assert renew(execution.job.id, "worker-owner", token)
    renewed, attempts_after = state(postgres_sessions, execution.job.id)
    assert renewed.lease_expires_at is not None
    assert before.lease_expires_at is not None
    assert renewed.lease_expires_at > before.lease_expires_at
    assert renewed.lease_token == token and attempts_after[0].id == attempts_before[0].id
    assert not renew(execution.job.id, "wrong-worker", token)
    assert not renew(execution.job.id, "worker-owner", UUID(int=0))
    with postgres_sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert not renew(execution.job.id, "worker-owner", token)
    complete = CompleteJobSuccessfully(factory)
    with pytest.raises(StaleLeaseError):
        complete(execution.job.id, "worker-owner", token)
    stale, stale_attempts = state(postgres_sessions, execution.job.id)
    assert stale.status == JobStatus.RUNNING.value
    assert stale_attempts[0].outcome == AttemptOutcome.RUNNING.value


def test_permanent_and_retryable_failures_persist_job_and_attempt(
    postgres_sessions: sessionmaker[Session],
) -> None:
    permanent, factory = claim_running(postgres_sessions)
    token = permanent.job.lease_token
    assert token is not None
    failed = RecordPermanentFailure(factory)(permanent.job.id, "worker-owner", token)
    stored, attempts = state(postgres_sessions, permanent.job.id)
    assert failed.job.status is JobStatus.FAILED and stored.completed_at is not None
    assert attempts[0].outcome == AttemptOutcome.PERMANENT_FAILURE.value

    retry, factory = claim_running(postgres_sessions)
    token = retry.job.lease_token
    assert token is not None
    retried = RecordRetryableFailure(factory, RetryPolicy(random_source=lambda: 0.0))(
        retry.job.id, "worker-owner", token
    )
    stored, attempts = state(postgres_sessions, retry.job.id)
    assert retried.job.status is JobStatus.RETRY_SCHEDULED
    assert stored.next_available_at > attempts[0].started_at
    assert attempts[0].outcome == AttemptOutcome.RETRYABLE_FAILURE.value
    assert attempts[0].next_attempt_at == stored.next_available_at


def test_cancellation_reconciliation_and_acknowledgement_persist(
    postgres_sessions: sessionmaker[Session],
) -> None:
    execution, factory = claim_running(postgres_sessions)
    token = execution.job.lease_token
    assert token is not None
    requested = RequestJobCancellation(factory)(execution.job.id)
    requested_state, requested_attempts = state(postgres_sessions, execution.job.id)
    assert requested.cancel_requested_at is not None
    assert requested_state.status == JobStatus.RUNNING.value
    assert requested_state.cancel_requested_at is not None
    assert requested_attempts[0].outcome == AttemptOutcome.RUNNING.value
    reconciled = RecordRetryableFailure(factory, RetryPolicy(random_source=lambda: 0.0))(
        execution.job.id, "worker-owner", token
    )
    stored, attempts = state(postgres_sessions, execution.job.id)
    assert reconciled.job.status is JobStatus.FAILED
    assert attempts[0].outcome == AttemptOutcome.RECONCILIATION_REQUIRED.value
    assert attempts[0].retry_decision == "reconcile_after_cancellation"
    assert stored.recovery_disposition == "reconcile"

    acknowledged, factory = claim_running(postgres_sessions)
    token = acknowledged.job.lease_token
    assert token is not None
    RequestJobCancellation(factory)(acknowledged.job.id)
    result = AcknowledgeJobCancellation(factory)(acknowledged.job.id, "worker-owner", token)
    stored, attempts = state(postgres_sessions, acknowledged.job.id)
    assert result.job.status is JobStatus.CANCELLED
    assert stored.status == JobStatus.CANCELLED.value
    assert attempts[0].outcome == AttemptOutcome.CANCELLED.value


def _expire_and_classify(
    sessions: sessionmaker[Session], execution: JobExecution, *, max_attempts: int | None = None
) -> None:
    with sessions.begin() as session:
        values: dict[str, object] = {
            "lease_expires_at": datetime.now(UTC) - timedelta(seconds=1),
            "recovery_disposition": "safe_retry",
        }
        if max_attempts is not None:
            values["max_attempts"] = max_attempts
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .values(**values)
        )


@pytest.mark.parametrize(
    ("max_attempts", "expected_status", "expected_decision"),
    [(3, JobStatus.RETRY_SCHEDULED, "safe_retry_scheduled"), (1, JobStatus.FAILED, "exhausted")],
)
def test_safe_retry_recovery_and_exhaustion_persist(
    postgres_sessions: sessionmaker[Session],
    max_attempts: int,
    expected_status: JobStatus,
    expected_decision: str,
) -> None:
    execution, factory = claim_running(postgres_sessions)
    _expire_and_classify(postgres_sessions, execution, max_attempts=max_attempts)
    recovery = RecoverExpiredLease(factory, RetryPolicy(random_source=lambda: 0.0))
    result = recovery()
    assert result is not None and result.job.status is expected_status
    stored, attempts = state(postgres_sessions, execution.job.id)
    assert stored.recovery_disposition == "safe_retry"
    assert attempts[0].outcome == AttemptOutcome.LEASE_EXPIRED.value
    assert attempts[0].retry_decision == expected_decision
    if expected_status is JobStatus.RETRY_SCHEDULED:
        assert stored.next_available_at == attempts[0].next_attempt_at
    else:
        assert stored.completed_at is not None and attempts[0].next_attempt_at is None
    stale_token = execution.job.lease_token
    assert stale_token is not None
    with pytest.raises(StaleLeaseError):
        CompleteJobSuccessfully(factory)(execution.job.id, "worker-owner", stale_token)


def test_attempt_update_failure_rolls_back_owned_transition(
    postgres_engine: Engine, postgres_sessions: sessionmaker[Session]
) -> None:
    execution, factory = claim_running(postgres_sessions)
    token = execution.job.lease_token
    assert token is not None
    with postgres_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE FUNCTION reject_attempt_update() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN RAISE EXCEPTION 'test attempt update rejection'; END $$"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER reject_attempt_update BEFORE UPDATE ON job_attempts "
            "FOR EACH ROW EXECUTE FUNCTION reject_attempt_update()"
        )
    before, before_attempts = state(postgres_sessions, execution.job.id)
    try:
        with pytest.raises(ProgrammingError, match="test attempt update rejection"):
            CompleteJobSuccessfully(factory)(execution.job.id, "worker-owner", token)
        after, after_attempts = state(postgres_sessions, execution.job.id)
        assert after.status == before.status == JobStatus.RUNNING.value
        assert after_attempts[0].outcome == before_attempts[0].outcome == "running"
    finally:
        with postgres_engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER reject_attempt_update ON job_attempts")
            connection.exec_driver_sql("DROP FUNCTION reject_attempt_update()")


def test_competing_recovery_attempts_recover_once(
    postgres_sessions: sessionmaker[Session],
) -> None:
    execution, factory = claim_running(postgres_sessions)
    _expire_and_classify(postgres_sessions, execution)
    recovery = RecoverExpiredLease(factory, RetryPolicy(random_source=lambda: 0.0))
    with postgres_sessions() as lock_holder:
        lock_holder.begin()
        lock_holder.execute(
            select(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .with_for_update()
        ).scalar_one()
        assert recovery() is None
        lock_holder.commit()
    result = recovery()
    assert result is not None
    stale_token = execution.job.lease_token
    assert stale_token is not None
    stored, attempts = state(postgres_sessions, execution.job.id)
    assert stored.status == JobStatus.RETRY_SCHEDULED.value
    assert len(attempts) == 1 and attempts[0].outcome == AttemptOutcome.LEASE_EXPIRED.value
