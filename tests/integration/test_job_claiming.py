from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from typing import TypeAlias, cast
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import techpulse.infrastructure.database.unit_of_work as unit_of_work_module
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
    StaleLeaseError,
)
from techpulse.application.jobs import EnqueueJob
from techpulse.config import Settings
from techpulse.domain.job_retry import RetryPolicy
from techpulse.domain.jobs import AttemptOutcome, JobStatus
from techpulse.infrastructure.database.engine import create_database_engine
from techpulse.infrastructure.database.models.jobs import BackgroundJobRecord, JobAttemptRecord
from techpulse.infrastructure.database.repositories.jobs import SqlAlchemyJobRepository
from techpulse.infrastructure.database.session import create_session_factory
from techpulse.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

AttemptPersistenceState: TypeAlias = tuple[
    UUID,
    int,
    str | None,
    UUID | None,
    datetime,
    datetime | None,
    str,
    str | None,
    str | None,
    str | None,
    datetime | None,
]
LeasePersistenceState: TypeAlias = tuple[
    str,
    str | None,
    UUID | None,
    datetime | None,
    int,
    datetime | None,
    datetime | None,
    str | None,
    str | None,
    tuple[AttemptPersistenceState, ...],
    datetime,
    str,
]


def make_claim_service(
    tmp_path: Path,
) -> tuple[ClaimJob, EnqueueJob, Engine, sessionmaker[Session]]:
    engine = create_database_engine(
        Settings(database_url=SecretStr(f"sqlite:///{tmp_path / 'claims.db'}"))
    )
    BackgroundJobRecord.metadata.create_all(engine)
    sessions = create_session_factory(engine)

    def unit_of_work_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sessions)

    return ClaimJob(unit_of_work_factory), EnqueueJob(unit_of_work_factory), engine, sessions


def add_scheduled_job(
    sessions: sessionmaker[Session],
    *,
    status: JobStatus,
    available_at: datetime,
    max_attempts: int = 3,
) -> UUID:
    job_id = uuid4()
    created = datetime.now(UTC) - timedelta(minutes=1)
    with sessions.begin() as session:
        session.add(
            BackgroundJobRecord(
                id=job_id,
                job_type="unit-test.scheduled",
                status=status.value,
                payload={},
                created_at=created,
                scheduled_at=available_at,
                next_available_at=available_at,
                attempt_count=0,
                max_attempts=max_attempts,
                recovery_disposition="none",
            )
        )
    return job_id


def make_running_job(
    tmp_path: Path,
) -> tuple[RenewJobLease, Engine, sessionmaker[Session], JobExecution]:
    claim, enqueue, engine, sessions = make_claim_service(tmp_path)
    job = enqueue("test.renew", {})
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == job.id)
            .values(next_available_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    execution = claim("worker-owner")
    assert execution is not None and execution.job.id == job.id

    def unit_of_work_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sessions)

    return RenewJobLease(unit_of_work_factory), engine, sessions, execution


def make_lifecycle_unit_of_work_factory(
    sessions: sessionmaker[Session],
) -> Callable[[], JobLifecycleUnitOfWork]:
    def unit_of_work_factory() -> JobLifecycleUnitOfWork:
        return cast(JobLifecycleUnitOfWork, SqlAlchemyUnitOfWork(sessions))

    return unit_of_work_factory


def make_recovery_service(
    sessions: sessionmaker[Session], retry_policy: RetryPolicy | None = None
) -> RecoverExpiredLease:
    return RecoverExpiredLease(
        make_lifecycle_unit_of_work_factory(sessions),
        retry_policy or RetryPolicy(random_source=lambda: 0.0),
    )


def lease_persistence_state(sessions: sessionmaker[Session], job_id: UUID) -> LeasePersistenceState:
    with sessions() as session:
        job = session.get(BackgroundJobRecord, job_id)
        assert job is not None
        attempts = session.scalars(
            select(JobAttemptRecord)
            .where(JobAttemptRecord.job_id == job_id)
            .order_by(JobAttemptRecord.attempt_number)
        ).all()
        return (
            job.status,
            job.worker_id,
            job.lease_token,
            job.lease_expires_at,
            job.attempt_count,
            job.completed_at,
            job.cancel_requested_at,
            job.error_category,
            job.error_message,
            tuple(
                (
                    attempt.id,
                    attempt.attempt_number,
                    attempt.worker_id,
                    attempt.lease_token,
                    attempt.started_at,
                    attempt.ended_at,
                    attempt.outcome,
                    attempt.error_category,
                    attempt.error_message,
                    attempt.retry_decision,
                    attempt.next_attempt_at,
                )
                for attempt in attempts
            ),
            job.next_available_at,
            job.recovery_disposition,
        )


def persisted_datetime(value: object) -> datetime:
    assert isinstance(value, datetime)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def test_claims_eligible_pending_job_and_persists_ownership_and_attempt(
    tmp_path: Path,
) -> None:
    claim, enqueue, engine, sessions = make_claim_service(tmp_path)
    try:
        queued = enqueue("test.pending", {})
        execution = claim("worker-alpha")

        assert execution is not None
        assert execution.job.id == queued.id
        assert execution.job.status is JobStatus.RUNNING
        assert execution.job.attempt_count == 1
        assert execution.job.worker_id == "worker-alpha"
        assert execution.job.lease_token is not None
        assert execution.job.lease_expires_at is not None
        assert execution.job.lease_expires_at > datetime.now(UTC)
        assert execution.attempt.job_id == queued.id
        assert execution.attempt.attempt_number == 1
        assert execution.attempt.worker_id == "worker-alpha"
        assert execution.attempt.lease_token == execution.job.lease_token
        assert execution.attempt.outcome is AttemptOutcome.RUNNING

        with sessions() as session:
            stored = session.get(BackgroundJobRecord, queued.id)
            attempts = session.scalars(
                select(JobAttemptRecord).where(JobAttemptRecord.job_id == queued.id)
            ).all()
            assert stored is not None
            assert stored.status == JobStatus.RUNNING.value
            assert stored.attempt_count == 1
            assert stored.worker_id == "worker-alpha"
            assert stored.lease_token == execution.job.lease_token
            assert len(attempts) == 1
            assert attempts[0].attempt_number == 1
    finally:
        engine.dispose()


def test_claims_due_retry_scheduled_job_with_next_attempt_number(tmp_path: Path) -> None:
    claim, _, engine, sessions = make_claim_service(tmp_path)
    job_id = uuid4()
    due_at = datetime.now(UTC) - timedelta(seconds=5)
    started_at = due_at - timedelta(seconds=10)
    try:
        with sessions.begin() as session:
            session.add(
                BackgroundJobRecord(
                    id=job_id,
                    job_type="test.retry",
                    status=JobStatus.RETRY_SCHEDULED.value,
                    payload={},
                    created_at=started_at,
                    scheduled_at=started_at,
                    next_available_at=due_at,
                    attempt_count=1,
                    max_attempts=3,
                    recovery_disposition="none",
                )
            )
            session.add(
                JobAttemptRecord(
                    job_id=job_id,
                    attempt_number=1,
                    worker_id="worker-before",
                    lease_token=uuid4(),
                    started_at=started_at,
                    ended_at=due_at,
                    outcome=AttemptOutcome.RETRYABLE_FAILURE.value,
                    retry_decision="scheduled",
                    next_attempt_at=due_at,
                )
            )

        execution = claim("worker-next")

        assert execution is not None
        assert execution.job.id == job_id
        assert execution.job.attempt_count == 2
        assert execution.attempt.attempt_number == 2
        with sessions() as session:
            attempts = session.scalars(
                select(JobAttemptRecord)
                .where(JobAttemptRecord.job_id == job_id)
                .order_by(JobAttemptRecord.attempt_number)
            ).all()
            assert [attempt.attempt_number for attempt in attempts] == [1, 2]
    finally:
        engine.dispose()


def test_future_and_exhausted_jobs_are_not_claimed(tmp_path: Path) -> None:
    claim, _, engine, sessions = make_claim_service(tmp_path)
    future_id = add_scheduled_job(
        sessions,
        status=JobStatus.PENDING,
        available_at=datetime.now(UTC) + timedelta(hours=1),
    )
    exhausted_id = uuid4()
    now = datetime.now(UTC) - timedelta(minutes=1)
    try:
        with sessions.begin() as session:
            session.add(
                BackgroundJobRecord(
                    id=exhausted_id,
                    job_type="test.exhausted",
                    status=JobStatus.PENDING.value,
                    payload={},
                    created_at=now,
                    scheduled_at=now,
                    next_available_at=now,
                    attempt_count=2,
                    max_attempts=2,
                    recovery_disposition="none",
                )
            )

        assert claim("worker-idle") is None
        with sessions() as session:
            future = session.get(BackgroundJobRecord, future_id)
            exhausted = session.get(BackgroundJobRecord, exhausted_id)
            assert future is not None and future.status == JobStatus.PENDING.value
            assert exhausted is not None and exhausted.status == JobStatus.PENDING.value
            assert future.attempt_count == 0
            assert exhausted.attempt_count == 2
            assert session.scalar(select(func.count()).select_from(JobAttemptRecord)) == 0
    finally:
        engine.dispose()


def test_concurrent_workers_do_not_claim_the_same_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claim, enqueue, engine, sessions = make_claim_service(tmp_path)
    at_repository_boundary = Barrier(2)

    class SynchronizedClaimRepository(SqlAlchemyJobRepository):
        def claim_next(
            self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
        ) -> JobExecution | None:
            at_repository_boundary.wait(timeout=10)
            return super().claim_next(
                worker_id=worker_id,
                lease_token=lease_token,
                lease_duration=lease_duration,
            )

    monkeypatch.setattr(unit_of_work_module, "SqlAlchemyJobRepository", SynchronizedClaimRepository)
    try:
        queued = enqueue("test.concurrent", {})

        def compete(worker_id: str) -> JobExecution | None:
            return claim(worker_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, ["worker-one", "worker-two"]))

        winners = [result for result in results if result is not None]
        assert len(winners) == 1
        winner = winners[0]
        assert winner.job.id == queued.id
        with sessions() as session:
            stored = session.get(BackgroundJobRecord, queued.id)
            attempts = session.scalars(
                select(JobAttemptRecord).where(JobAttemptRecord.job_id == queued.id)
            ).all()
            assert stored is not None
            assert stored.status == JobStatus.RUNNING.value
            assert stored.attempt_count == 1
            assert stored.worker_id == winner.job.worker_id
            assert stored.lease_token == winner.job.lease_token
            assert len(attempts) == 1
            assert attempts[0].lease_token == stored.lease_token
    finally:
        engine.dispose()


def test_rolled_back_claim_leaves_job_and_attempt_state_unchanged(tmp_path: Path) -> None:
    _, enqueue, engine, sessions = make_claim_service(tmp_path)
    job = enqueue("test.rollback", {})
    try:
        try:
            with SqlAlchemyUnitOfWork(sessions) as unit_of_work:
                assert unit_of_work.jobs is not None
                assert (
                    unit_of_work.jobs.claim_next(
                        worker_id="worker-rollback",
                        lease_token=uuid4(),
                        lease_duration=timedelta(seconds=60),
                    )
                    is not None
                )
                raise RuntimeError("force outer transaction rollback")
        except RuntimeError as error:
            assert str(error) == "force outer transaction rollback"

        with sessions() as session:
            stored = session.get(BackgroundJobRecord, job.id)
            attempt_count = session.scalar(
                select(func.count())
                .select_from(JobAttemptRecord)
                .where(JobAttemptRecord.job_id == job.id)
            )
            assert stored is not None
            assert stored.status == JobStatus.PENDING.value
            assert stored.attempt_count == 0
            assert attempt_count == 0
    finally:
        engine.dispose()


def test_lease_renewal_updates_only_expiry_and_preserves_attempt_history(
    tmp_path: Path,
) -> None:
    renew, engine, sessions, execution = make_running_job(tmp_path)
    job_id = execution.job.id
    token = execution.job.lease_token
    assert token is not None
    expected_old_expiry = datetime.now(UTC) + timedelta(seconds=20)
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == job_id)
            .values(lease_expires_at=expected_old_expiry)
        )
    before = lease_persistence_state(sessions, job_id)
    try:
        assert renew(job_id, "worker-owner", token) is True
        after = lease_persistence_state(sessions, job_id)

        assert after[0] == JobStatus.RUNNING.value
        assert after[1] == "worker-owner"
        assert after[2] == token
        renewed_expiry = persisted_datetime(after[3])
        assert renewed_expiry > expected_old_expiry
        assert after[4] == before[4] == 1
        assert after[5] == before[5]
    finally:
        engine.dispose()


@pytest.mark.parametrize("failure", ["expired", "worker", "token", "job_id", "cancelled"])
def test_invalid_lease_renewal_returns_false_without_mutating_job_or_attempt(
    tmp_path: Path, failure: str
) -> None:
    renew, engine, sessions, execution = make_running_job(tmp_path)
    job_id = execution.job.id
    token = execution.job.lease_token
    assert token is not None
    worker_id = "worker-owner"
    if failure == "expired":
        with sessions.begin() as session:
            session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
    elif failure == "cancelled":
        with sessions.begin() as session:
            session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(cancel_requested_at=datetime.now(UTC))
            )
    elif failure == "worker":
        worker_id = "different-worker"
    elif failure == "token":
        token = uuid4()
    elif failure == "job_id":
        job_id = uuid4()

    persisted_id = execution.job.id
    before = lease_persistence_state(sessions, persisted_id)
    try:
        assert renew(job_id, worker_id, token) is False
        assert lease_persistence_state(sessions, persisted_id) == before
    finally:
        engine.dispose()


def test_concurrent_renewals_keep_one_token_and_do_not_change_attempts(tmp_path: Path) -> None:
    renew, engine, sessions, execution = make_running_job(tmp_path)
    job_id = execution.job.id
    token = execution.job.lease_token
    assert token is not None
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == job_id)
            .values(lease_expires_at=datetime.now(UTC) + timedelta(seconds=2))
        )
    before = lease_persistence_state(sessions, job_id)
    gate = Barrier(2)

    def renew_together() -> bool:
        gate.wait(timeout=10)
        return renew(job_id, "worker-owner", token)

    def compete(_: int) -> bool:
        return renew_together()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, range(2)))

        assert results == [True, True]
        after = lease_persistence_state(sessions, job_id)
        assert after[0] == JobStatus.RUNNING.value
        assert after[1] == "worker-owner"
        assert after[2] == token
        assert persisted_datetime(after[3]) > persisted_datetime(before[3])
        assert after[4:] == before[4:]
    finally:
        engine.dispose()


def test_successful_completion_atomically_finishes_job_and_attempt(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    complete = CompleteJobSuccessfully(make_lifecycle_unit_of_work_factory(sessions))
    token = execution.job.lease_token
    assert token is not None
    try:
        result = complete(execution.job.id, "worker-owner", token)

        assert result.job.status is JobStatus.SUCCEEDED
        assert result.job.completed_at is not None
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.SUCCEEDED
        assert result.attempt.ended_at is not None
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.SUCCEEDED.value
        assert state[1:3] == (None, None)
        assert state[4] == 1
        assert state[5] is not None
        assert state[9][0][1] == 1
        assert state[9][0][6] == AttemptOutcome.SUCCEEDED.value
        assert state[9][0][5] is not None
    finally:
        engine.dispose()


def test_permanent_failure_atomically_finishes_job_and_attempt(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    fail = RecordPermanentFailure(make_lifecycle_unit_of_work_factory(sessions))
    token = execution.job.lease_token
    assert token is not None
    try:
        result = fail(
            execution.job.id,
            "worker-owner",
            token,
            error_category="invalid_job",
            error_message="job could not be processed",
        )

        assert result.job.status is JobStatus.FAILED
        assert result.job.completed_at is not None
        assert result.job.error_category == "invalid_job"
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.PERMANENT_FAILURE
        assert result.attempt.retry_decision == "permanent"
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.FAILED.value
        assert state[1:3] == (None, None)
        assert state[7] == "invalid_job"
        assert state[9][0][6] == AttemptOutcome.PERMANENT_FAILURE.value
        assert state[9][0][7] == "invalid_job"
    finally:
        engine.dispose()


@pytest.mark.parametrize("failure", ["worker", "token", "expired", "job_id"])
def test_completion_rejects_invalid_lease_without_mutating_state(
    tmp_path: Path, failure: str
) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    complete = CompleteJobSuccessfully(make_lifecycle_unit_of_work_factory(sessions))
    token = execution.job.lease_token
    assert token is not None
    job_id = execution.job.id
    worker_id = "worker-owner"
    if failure == "worker":
        worker_id = "worker-stale"
    elif failure == "token":
        token = uuid4()
    elif failure == "expired":
        with sessions.begin() as session:
            session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
    elif failure == "job_id":
        job_id = uuid4()

    state_job_id = execution.job.id
    before = lease_persistence_state(sessions, state_job_id)
    try:
        with pytest.raises(StaleLeaseError):
            complete(job_id, worker_id, token)
        assert lease_persistence_state(sessions, state_job_id) == before
    finally:
        engine.dispose()


def test_attempt_update_failure_rolls_back_job_completion_atomically(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    complete = CompleteJobSuccessfully(make_lifecycle_unit_of_work_factory(sessions))
    token = execution.job.lease_token
    assert token is not None
    with sessions.begin() as session:
        session.connection().exec_driver_sql(
            "CREATE TRIGGER reject_attempt_finish BEFORE UPDATE ON job_attempts "
            "BEGIN SELECT RAISE(ABORT, 'test attempt update rejection'); END"
        )
    before = lease_persistence_state(sessions, execution.job.id)
    try:
        with pytest.raises(IntegrityError, match="test attempt update rejection"):
            complete(execution.job.id, "worker-owner", token)
        assert lease_persistence_state(sessions, execution.job.id) == before
    finally:
        engine.dispose()


def test_cancellation_acknowledgement_persists_job_and_attempt_atomically(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    requested_at = datetime.now(UTC) - timedelta(seconds=1)
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .values(cancel_requested_at=requested_at)
        )
    token = execution.job.lease_token
    assert token is not None
    acknowledge = AcknowledgeJobCancellation(make_lifecycle_unit_of_work_factory(sessions))
    try:
        result = acknowledge(execution.job.id, "worker-owner", token)
        assert result.job.status is JobStatus.CANCELLED
        assert result.job.cancel_requested_at == requested_at
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.CANCELLED

        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.CANCELLED.value
        assert state[1:3] == (None, None)
        assert state[5] is not None
        assert persisted_datetime(state[6]) == requested_at
        assert state[9][0][6] == AttemptOutcome.CANCELLED.value
        assert state[9][0][5] is not None
    finally:
        engine.dispose()


def test_competing_completion_and_permanent_failure_allow_only_one_transition(
    tmp_path: Path,
) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    unit_of_work_factory = make_lifecycle_unit_of_work_factory(sessions)
    complete = CompleteJobSuccessfully(unit_of_work_factory)
    fail = RecordPermanentFailure(unit_of_work_factory)
    token = execution.job.lease_token
    assert token is not None
    gate = Barrier(2)

    def run_completion() -> str:
        gate.wait(timeout=10)
        try:
            complete(execution.job.id, "worker-owner", token)
        except StaleLeaseError:
            return "stale"
        return "succeeded"

    def run_failure() -> str:
        gate.wait(timeout=10)
        try:
            fail(execution.job.id, "worker-owner", token)
        except StaleLeaseError:
            return "stale"
        return "failed"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(run_completion), pool.submit(run_failure)]
            outcomes = [future.result() for future in results]

        assert outcomes.count("stale") == 1
        assert outcomes.count("succeeded") + outcomes.count("failed") == 1
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] in {JobStatus.SUCCEEDED.value, JobStatus.FAILED.value}
        assert state[1:3] == (None, None)
        assert state[4] == 1
        assert len(state[9]) == 1
        assert state[9][0][6] in {
            AttemptOutcome.SUCCEEDED.value,
            AttemptOutcome.PERMANENT_FAILURE.value,
        }
        assert (state[0] == JobStatus.SUCCEEDED.value) == (
            state[9][0][6] == AttemptOutcome.SUCCEEDED.value
        )
    finally:
        engine.dispose()


def test_retryable_failure_persists_scheduled_retry_atomically(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    retry = RecordRetryableFailure(
        make_lifecycle_unit_of_work_factory(sessions),
        RetryPolicy(random_source=lambda: 0.0),
    )
    token = execution.job.lease_token
    assert token is not None
    try:
        result = retry(
            execution.job.id,
            "worker-owner",
            token,
            error_category="temporary_source_error",
            error_message="source temporarily unavailable",
        )

        assert result.job.status is JobStatus.RETRY_SCHEDULED
        assert result.job.completed_at is None
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.RETRYABLE_FAILURE
        assert result.attempt.retry_decision == "scheduled"
        assert result.attempt.next_attempt_at == result.job.next_available_at
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.RETRY_SCHEDULED.value
        assert state[1:3] == (None, None)
        assert state[4] == 1
        assert state[5] is None
        assert persisted_datetime(state[10]) == result.job.next_available_at
        assert state[9][0][6] == AttemptOutcome.RETRYABLE_FAILURE.value
        assert state[9][0][9] == "scheduled"
        assert persisted_datetime(state[9][0][10]) == result.attempt.next_attempt_at
        assert state[9][0][7] == "temporary_source_error"
    finally:
        engine.dispose()


def test_retryable_failure_with_cancellation_persists_reconciliation_not_retry(
    tmp_path: Path,
) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    token = execution.job.lease_token
    assert token is not None
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .values(cancel_requested_at=datetime.now(UTC))
        )
    retry = RecordRetryableFailure(
        make_lifecycle_unit_of_work_factory(sessions),
        RetryPolicy(random_source=lambda: pytest.fail("reconciliation must not schedule retry")),
    )
    try:
        result = retry(execution.job.id, "worker-owner", token)

        assert result.job.status is JobStatus.FAILED
        assert result.job.recovery_disposition.value == "reconcile"
        assert result.job.completed_at is not None
        assert result.job.cancel_requested_at is not None
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
        assert result.attempt.retry_decision == "reconcile_after_cancellation"
        assert result.attempt.next_attempt_at is None
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.FAILED.value
        assert state[1:3] == (None, None)
        assert state[5] is not None
        assert state[6] is not None
        assert state[11] == "reconcile"
        assert state[9][0][6] == AttemptOutcome.RECONCILIATION_REQUIRED.value
        assert state[9][0][9] == "reconcile_after_cancellation"
        assert state[9][0][10] is None
    finally:
        engine.dispose()


@pytest.mark.parametrize("failure", ["worker", "token", "expired", "job_id"])
def test_retryable_failure_rejects_invalid_lease_without_mutating_state(
    tmp_path: Path, failure: str
) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    retry = RecordRetryableFailure(
        make_lifecycle_unit_of_work_factory(sessions),
        RetryPolicy(random_source=lambda: 0.0),
    )
    token = execution.job.lease_token
    assert token is not None
    job_id = execution.job.id
    worker_id = "worker-owner"
    if failure == "worker":
        worker_id = "worker-stale"
    elif failure == "token":
        token = uuid4()
    elif failure == "expired":
        with sessions.begin() as session:
            session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
    elif failure == "job_id":
        job_id = uuid4()

    before = lease_persistence_state(sessions, execution.job.id)
    try:
        with pytest.raises(StaleLeaseError):
            retry(job_id, worker_id, token)
        assert lease_persistence_state(sessions, execution.job.id) == before
    finally:
        engine.dispose()


def test_attempt_update_failure_rolls_back_retry_schedule_atomically(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    retry = RecordRetryableFailure(
        make_lifecycle_unit_of_work_factory(sessions),
        RetryPolicy(random_source=lambda: 0.0),
    )
    token = execution.job.lease_token
    assert token is not None
    with sessions.begin() as session:
        session.connection().exec_driver_sql(
            "CREATE TRIGGER reject_retry_attempt_finish BEFORE UPDATE ON job_attempts "
            "BEGIN SELECT RAISE(ABORT, 'test retry attempt update rejection'); END"
        )
    before = lease_persistence_state(sessions, execution.job.id)
    try:
        with pytest.raises(IntegrityError, match="test retry attempt update rejection"):
            retry(execution.job.id, "worker-owner", token)
        assert lease_persistence_state(sessions, execution.job.id) == before
    finally:
        engine.dispose()


def test_competing_retry_and_completion_allow_only_one_transition(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    factory = make_lifecycle_unit_of_work_factory(sessions)
    retry = RecordRetryableFailure(factory, RetryPolicy(random_source=lambda: 0.0))
    complete = CompleteJobSuccessfully(factory)
    token = execution.job.lease_token
    assert token is not None
    gate = Barrier(2)

    def run_retry() -> str:
        gate.wait(timeout=10)
        try:
            retry(execution.job.id, "worker-owner", token)
        except StaleLeaseError:
            return "stale"
        return "retry_scheduled"

    def run_completion() -> str:
        gate.wait(timeout=10)
        try:
            complete(execution.job.id, "worker-owner", token)
        except StaleLeaseError:
            return "stale"
        return "succeeded"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run_retry), pool.submit(run_completion)]
            outcomes = [future.result() for future in futures]

        assert outcomes.count("stale") == 1
        assert outcomes.count("retry_scheduled") + outcomes.count("succeeded") == 1
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] in {JobStatus.RETRY_SCHEDULED.value, JobStatus.SUCCEEDED.value}
        assert state[4] == 1
        assert len(state[9]) == 1
        if state[0] == JobStatus.RETRY_SCHEDULED.value:
            assert state[9][0][6] == AttemptOutcome.RETRYABLE_FAILURE.value
            assert state[9][0][9] == "scheduled"
            assert persisted_datetime(state[10]) == persisted_datetime(state[9][0][10])
        else:
            assert state[9][0][6] == AttemptOutcome.SUCCEEDED.value
    finally:
        engine.dispose()


def mark_expired(
    sessions: sessionmaker[Session],
    job_id: UUID,
    *,
    disposition: str = "none",
    exhausted: bool = False,
) -> None:
    with sessions.begin() as session:
        values: dict[str, object] = {
            "lease_expires_at": datetime.now(UTC) - timedelta(seconds=2),
            "recovery_disposition": disposition,
        }
        if exhausted:
            values["max_attempts"] = 1
        session.execute(
            update(BackgroundJobRecord).where(BackgroundJobRecord.id == job_id).values(**values)
        )


def test_expired_safe_retry_schedules_next_attempt_and_finishes_attempt(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    token = execution.job.lease_token
    assert token is not None
    mark_expired(sessions, execution.job.id, disposition="safe_retry")
    recover = make_recovery_service(sessions)
    try:
        result = recover()

        assert result is not None
        assert result.job.status is JobStatus.RETRY_SCHEDULED
        assert result.job.recovery_disposition.value == "safe_retry"
        assert result.job.completed_at is None
        assert result.job.worker_id is None
        assert result.job.lease_token is None
        assert result.attempt.outcome is AttemptOutcome.LEASE_EXPIRED
        assert result.attempt.retry_decision == "safe_retry_scheduled"
        assert result.attempt.next_attempt_at == result.job.next_available_at
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.RETRY_SCHEDULED.value
        assert state[1:3] == (None, None)
        assert persisted_datetime(state[10]) == result.job.next_available_at
        assert state[11] == "safe_retry"
        assert state[9][0][6] == AttemptOutcome.LEASE_EXPIRED.value
        assert persisted_datetime(state[9][0][10]) == result.attempt.next_attempt_at
        with pytest.raises(StaleLeaseError):
            CompleteJobSuccessfully(make_lifecycle_unit_of_work_factory(sessions))(
                execution.job.id, "worker-owner", token
            )
        assert lease_persistence_state(sessions, execution.job.id) == state
    finally:
        engine.dispose()


def test_expired_safe_retry_with_exhausted_attempts_fails_without_retry(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    mark_expired(sessions, execution.job.id, disposition="safe_retry", exhausted=True)
    try:
        result = make_recovery_service(sessions)()

        assert result is not None
        assert result.job.status is JobStatus.FAILED
        assert result.job.completed_at is not None
        assert result.job.recovery_disposition.value == "safe_retry"
        assert result.attempt.outcome is AttemptOutcome.LEASE_EXPIRED
        assert result.attempt.retry_decision == "exhausted"
        assert result.attempt.next_attempt_at is None
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.FAILED.value
        assert state[5] is not None
        assert state[11] == "safe_retry"
        assert state[9][0][6] == AttemptOutcome.LEASE_EXPIRED.value
        assert state[9][0][9] == "exhausted"
        assert state[9][0][10] is None
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("disposition", "expected_disposition", "expected_decision"),
    [
        ("none", "reconcile", "unclassified_reconcile"),
        ("reconcile", "reconcile", "reconcile"),
        ("manual_intervention", "manual_intervention", "manual_intervention"),
    ],
)
def test_expired_unclassified_or_manual_job_requires_reconciliation(
    tmp_path: Path, disposition: str, expected_disposition: str, expected_decision: str
) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    mark_expired(sessions, execution.job.id, disposition=disposition)
    try:
        result = make_recovery_service(sessions)()

        assert result is not None
        assert result.job.status is JobStatus.FAILED
        assert result.job.recovery_disposition.value == expected_disposition
        assert result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
        assert result.attempt.retry_decision == expected_decision
        assert result.attempt.next_attempt_at is None
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.FAILED.value
        assert state[1:3] == (None, None)
        assert state[5] is not None
        assert state[11] == expected_disposition
        assert state[9][0][6] == AttemptOutcome.RECONCILIATION_REQUIRED.value
        assert state[9][0][9] == expected_decision
        assert state[9][0][10] is None
    finally:
        engine.dispose()


def test_expired_safe_retry_with_cancellation_requires_reconciliation(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    with sessions.begin() as session:
        session.execute(
            update(BackgroundJobRecord)
            .where(BackgroundJobRecord.id == execution.job.id)
            .values(
                recovery_disposition="safe_retry",
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=2),
                cancel_requested_at=datetime.now(UTC) - timedelta(seconds=3),
            )
        )
    policy = RetryPolicy(random_source=lambda: pytest.fail("cancelled recovery must not retry"))
    try:
        result = make_recovery_service(sessions, policy)()

        assert result is not None
        assert result.job.status is JobStatus.FAILED
        assert result.job.recovery_disposition.value == "reconcile"
        assert result.job.cancel_requested_at is not None
        assert result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
        assert result.attempt.retry_decision == "reconcile_after_cancellation"
        assert result.attempt.next_attempt_at is None
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[11] == "reconcile"
        assert state[9][0][6] == AttemptOutcome.RECONCILIATION_REQUIRED.value
        assert state[9][0][10] is None
    finally:
        engine.dispose()


def test_recovery_ignores_unexpired_and_non_running_jobs(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    recover = make_recovery_service(sessions)
    job_id = execution.job.id
    before = lease_persistence_state(sessions, job_id)
    try:
        assert recover() is None
        assert lease_persistence_state(sessions, job_id) == before

        pending = EnqueueJob(make_claim_service_unit_of_work_factory(sessions))(
            "test.recovery.pending", {}
        )
        assert recover() is None
        assert lease_persistence_state(sessions, pending.id)[0] == JobStatus.PENDING.value
    finally:
        engine.dispose()


def test_recovery_does_not_claim_a_pending_job(tmp_path: Path) -> None:
    _, enqueue, engine, sessions = make_claim_service(tmp_path)
    pending = enqueue("test.recovery.only_pending", {})
    recover = make_recovery_service(sessions)
    before = lease_persistence_state(sessions, pending.id)
    try:
        assert recover() is None
        assert lease_persistence_state(sessions, pending.id) == before
    finally:
        engine.dispose()


def make_claim_service_unit_of_work_factory(
    sessions: sessionmaker[Session],
) -> Callable[[], SqlAlchemyUnitOfWork]:
    def unit_of_work_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sessions)

    return unit_of_work_factory


def test_attempt_update_failure_rolls_back_expired_recovery_atomically(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    mark_expired(sessions, execution.job.id, disposition="safe_retry")
    with sessions.begin() as session:
        session.connection().exec_driver_sql(
            "CREATE TRIGGER reject_recovery_attempt_finish BEFORE UPDATE ON job_attempts "
            "BEGIN SELECT RAISE(ABORT, 'test recovery attempt update rejection'); END"
        )
    before = lease_persistence_state(sessions, execution.job.id)
    try:
        with pytest.raises(IntegrityError, match="test recovery attempt update rejection"):
            make_recovery_service(sessions)()
        assert lease_persistence_state(sessions, execution.job.id) == before
    finally:
        engine.dispose()


def test_concurrent_expired_lease_recovery_transitions_one_job_once(tmp_path: Path) -> None:
    _, engine, sessions, execution = make_running_job(tmp_path)
    mark_expired(sessions, execution.job.id, disposition="safe_retry")
    recover = make_recovery_service(sessions)
    gate = Barrier(2)

    def compete() -> JobExecution | None:
        gate.wait(timeout=10)
        return recover()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: compete(), range(2)))

        recovered = [result for result in results if result is not None]
        assert len(recovered) == 1
        state = lease_persistence_state(sessions, execution.job.id)
        assert state[0] == JobStatus.RETRY_SCHEDULED.value
        assert state[4] == 1
        assert state[1:3] == (None, None)
        assert len(state[9]) == 1
        assert state[9][0][6] == AttemptOutcome.LEASE_EXPIRED.value
        assert state[9][0][9] == "safe_retry_scheduled"
        assert persisted_datetime(state[10]) == persisted_datetime(state[9][0][10])
    finally:
        engine.dispose()
