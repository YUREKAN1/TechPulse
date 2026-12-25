"""SQLAlchemy job repository with savepoint-safe idempotent insertion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import Interval, bindparam, exists, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from techpulse.application.job_lifecycle import (
    JobExecution,
    JobNotFoundError,
    JobTransition,
    OwnedTransition,
    StaleLeaseError,
)
from techpulse.domain.job_payloads import deserialize_job_payload, serialize_job_payload
from techpulse.domain.jobs import (
    AttemptOutcome,
    BackgroundJob,
    JobAttempt,
    JobStatus,
    RecoveryDisposition,
)
from techpulse.infrastructure.database.models.jobs import BackgroundJobRecord, JobAttemptRecord


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _as_utc_optional(value: datetime | None) -> datetime | None:
    return _as_utc(value) if value is not None else None


def to_domain(record: BackgroundJobRecord) -> BackgroundJob:
    return BackgroundJob(
        id=record.id,
        job_type=record.job_type,
        status=JobStatus(record.status),
        payload=deserialize_job_payload(record.payload),
        created_at=_as_utc(record.created_at),
        scheduled_at=_as_utc(record.scheduled_at),
        next_available_at=_as_utc(record.next_available_at),
        completed_at=_as_utc_optional(record.completed_at),
        attempt_count=record.attempt_count,
        max_attempts=record.max_attempts,
        worker_id=record.worker_id,
        lease_token=record.lease_token,
        lease_expires_at=_as_utc_optional(record.lease_expires_at),
        cancel_requested_at=_as_utc_optional(record.cancel_requested_at),
        recovery_disposition=RecoveryDisposition(record.recovery_disposition),
        error_category=record.error_category,
        error_message=record.error_message,
        idempotency_key=record.idempotency_key,
        request_fingerprint=record.request_fingerprint,
        correlation_id=record.correlation_id,
    )


def attempt_to_domain(record: JobAttemptRecord) -> JobAttempt:
    return JobAttempt(
        job_id=record.job_id,
        attempt_number=record.attempt_number,
        worker_id=record.worker_id,
        lease_token=record.lease_token,
        started_at=_as_utc(record.started_at),
        id=record.id,
        ended_at=_as_utc_optional(record.ended_at),
        outcome=AttemptOutcome(record.outcome),
        error_category=record.error_category,
        error_message=record.error_message,
        retry_decision=record.retry_decision,
        next_attempt_at=_as_utc_optional(record.next_attempt_at),
    )


class SqlAlchemyJobRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def renew_lease(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        lease_duration: timedelta,
    ) -> bool:
        """Extend a live, uncancelled lease using one conditional update."""
        if self._session.bind is None:
            raise RuntimeError("job repository session is not bound to an engine")
        dialect = self._session.bind.dialect.name
        owner_predicates = (
            BackgroundJobRecord.id == job_id,
            BackgroundJobRecord.status == JobStatus.RUNNING.value,
            BackgroundJobRecord.worker_id == worker_id,
            BackgroundJobRecord.lease_token == lease_token,
            BackgroundJobRecord.cancel_requested_at.is_(None),
        )
        if dialect == "sqlite":
            statement = (
                update(BackgroundJobRecord)
                .where(
                    *owner_predicates,
                    func.julianday(BackgroundJobRecord.lease_expires_at) > func.julianday("now"),
                )
                .values(
                    lease_expires_at=func.strftime(
                        "%Y-%m-%d %H:%M:%f",
                        "now",
                        func.printf("+%f seconds", lease_duration.total_seconds()),
                    )
                )
                .execution_options(synchronize_session=False)
            )
        elif dialect == "postgresql":
            duration = bindparam("lease_duration", value=lease_duration, type_=Interval())
            statement = (
                update(BackgroundJobRecord)
                .where(
                    *owner_predicates,
                    BackgroundJobRecord.lease_expires_at > func.clock_timestamp(),
                )
                .values(lease_expires_at=func.clock_timestamp() + duration)
                .execution_options(synchronize_session=False)
            )
        else:
            raise RuntimeError(f"unsupported database dialect for lease renewal: {dialect}")
        result = cast(CursorResult[object], self._session.execute(statement))
        return result.rowcount == 1

    def transition_owned(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        transition: OwnedTransition,
    ) -> JobExecution:
        """Persist supported owned transitions under a database lease fence.

        SQLite takes its write lock with a conditional no-op update before
        loading transition state. PostgreSQL locks the matching row. The final
        job and attempt updates remain in the caller-owned transaction.
        """
        if self._session.bind is None:
            raise RuntimeError("job repository session is not bound to an engine")
        dialect = self._session.bind.dialect.name
        if dialect == "sqlite":
            locked = self._lock_owned_sqlite(job_id, worker_id, lease_token)
        elif dialect == "postgresql":
            locked = self._lock_owned_postgresql(job_id, worker_id, lease_token)
        else:
            raise RuntimeError(f"unsupported database dialect for owned transition: {dialect}")
        if not locked:
            raise StaleLeaseError("job lease is missing, expired, or no longer owned")

        record = self._session.get(BackgroundJobRecord, job_id)
        if record is None:
            raise JobNotFoundError("job not found")
        attempt_record = self._session.scalar(
            select(JobAttemptRecord).where(
                JobAttemptRecord.job_id == job_id,
                JobAttemptRecord.attempt_number == record.attempt_count,
                JobAttemptRecord.worker_id == worker_id,
                JobAttemptRecord.lease_token == lease_token,
                JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                JobAttemptRecord.ended_at.is_(None),
            )
        )
        if attempt_record is None:
            raise StaleLeaseError("active job attempt is missing or no longer owned")

        database_now = self._database_now(dialect)
        next_job, next_attempt = transition(
            to_domain(record), attempt_to_domain(attempt_record), database_now
        )
        is_success = (
            next_job.status is JobStatus.SUCCEEDED
            and next_attempt.outcome is AttemptOutcome.SUCCEEDED
        )
        is_permanent_failure = (
            next_job.status is JobStatus.FAILED
            and next_attempt.outcome is AttemptOutcome.PERMANENT_FAILURE
        )
        is_retry_scheduled = (
            next_job.status is JobStatus.RETRY_SCHEDULED
            and next_attempt.outcome is AttemptOutcome.RETRYABLE_FAILURE
            and next_attempt.retry_decision == "scheduled"
            and next_job.next_available_at == next_attempt.next_attempt_at
            and next_attempt.next_attempt_at is not None
        )
        is_retry_exhausted = (
            next_job.status is JobStatus.FAILED
            and next_attempt.outcome is AttemptOutcome.RETRYABLE_FAILURE
            and next_attempt.retry_decision == "exhausted"
            and next_attempt.next_attempt_at is None
        )
        is_cancellation_reconciliation = (
            next_job.status is JobStatus.FAILED
            and next_attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
            and next_job.recovery_disposition is RecoveryDisposition.RECONCILE
            and next_job.cancel_requested_at is not None
            and next_attempt.retry_decision == "reconcile_after_cancellation"
            and next_attempt.next_attempt_at is None
        )
        is_cancellation_acknowledged = (
            next_job.status is JobStatus.CANCELLED
            and next_attempt.outcome is AttemptOutcome.CANCELLED
            and next_job.cancel_requested_at is not None
            and next_attempt.next_attempt_at is None
        )
        if not (
            is_success
            or is_permanent_failure
            or is_retry_scheduled
            or is_retry_exhausted
            or is_cancellation_reconciliation
            or is_cancellation_acknowledged
        ):
            raise NotImplementedError(
                "owned transition persistence does not support this job and attempt outcome"
            )

        owner_predicates = self._owned_predicates(job_id, worker_id, lease_token, dialect)
        job_values = {
            "status": next_job.status.value,
            "completed_at": next_job.completed_at,
            "next_available_at": next_job.next_available_at,
            "worker_id": next_job.worker_id,
            "lease_token": next_job.lease_token,
            "lease_expires_at": next_job.lease_expires_at,
            "recovery_disposition": next_job.recovery_disposition.value,
            "error_category": next_job.error_category,
            "error_message": next_job.error_message,
        }
        if is_success:
            owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_(None),)
        elif is_retry_scheduled or is_retry_exhausted:
            owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_(None),)
        elif is_cancellation_reconciliation:
            owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_not(None),)
        elif is_cancellation_acknowledged:
            owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_not(None),)
        job_result = cast(
            CursorResult[object],
            self._session.execute(
                update(BackgroundJobRecord)
                .where(*owner_predicates)
                .values(**job_values)
                .execution_options(synchronize_session=False)
            ),
        )
        if job_result.rowcount != 1:
            raise StaleLeaseError("job lease changed before transition could be persisted")

        attempt_result = cast(
            CursorResult[object],
            self._session.execute(
                update(JobAttemptRecord)
                .where(
                    JobAttemptRecord.id == attempt_record.id,
                    JobAttemptRecord.job_id == job_id,
                    JobAttemptRecord.attempt_number == record.attempt_count,
                    JobAttemptRecord.worker_id == worker_id,
                    JobAttemptRecord.lease_token == lease_token,
                    JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                    JobAttemptRecord.ended_at.is_(None),
                )
                .values(
                    ended_at=next_attempt.ended_at,
                    outcome=next_attempt.outcome.value,
                    error_category=next_attempt.error_category,
                    error_message=next_attempt.error_message,
                    retry_decision=next_attempt.retry_decision,
                    next_attempt_at=next_attempt.next_attempt_at,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        if attempt_result.rowcount != 1:
            raise StaleLeaseError("active job attempt changed before transition could be persisted")
        return JobExecution(next_job, next_attempt)

    def transition_job(self, *, job_id: UUID, transition: JobTransition) -> BackgroundJob:
        """Serialize and persist a non-owner job transition in the caller's transaction."""
        if self._session.bind is None:
            raise RuntimeError("job repository session is not bound to an engine")
        dialect = self._session.bind.dialect.name
        if dialect == "sqlite":
            self._session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(status=BackgroundJobRecord.status)
                .execution_options(synchronize_session=False)
            )
        elif dialect != "postgresql":
            raise RuntimeError(f"unsupported database dialect for job transition: {dialect}")
        statement = select(BackgroundJobRecord).where(BackgroundJobRecord.id == job_id)
        if dialect == "postgresql":
            statement = statement.with_for_update()
        record = self._session.scalar(statement)
        if record is None:
            raise JobNotFoundError("job not found")
        database_now = self._database_now(dialect)
        next_job = transition(to_domain(record), database_now)
        result = cast(
            CursorResult[object],
            self._session.execute(
                update(BackgroundJobRecord)
                .where(BackgroundJobRecord.id == job_id)
                .values(
                    status=next_job.status.value,
                    cancel_requested_at=next_job.cancel_requested_at,
                    completed_at=next_job.completed_at,
                    worker_id=next_job.worker_id,
                    lease_token=next_job.lease_token,
                    lease_expires_at=next_job.lease_expires_at,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        if result.rowcount != 1:
            raise JobNotFoundError("job not found")
        return next_job

    def _owned_predicates(
        self,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        dialect: str,
    ) -> tuple[ColumnElement[bool], ...]:
        expiry_is_live = (
            func.julianday(BackgroundJobRecord.lease_expires_at) > func.julianday("now")
            if dialect == "sqlite"
            else BackgroundJobRecord.lease_expires_at > func.clock_timestamp()
        )
        active_attempt_exists = exists(
            select(JobAttemptRecord.id).where(
                JobAttemptRecord.job_id == BackgroundJobRecord.id,
                JobAttemptRecord.attempt_number == BackgroundJobRecord.attempt_count,
                JobAttemptRecord.worker_id == worker_id,
                JobAttemptRecord.lease_token == lease_token,
                JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                JobAttemptRecord.ended_at.is_(None),
            )
        )
        return (
            BackgroundJobRecord.id == job_id,
            BackgroundJobRecord.status == JobStatus.RUNNING.value,
            BackgroundJobRecord.worker_id == worker_id,
            BackgroundJobRecord.lease_token == lease_token,
            expiry_is_live,
            active_attempt_exists,
        )

    def recover_one_expired(self, *, transition: OwnedTransition) -> JobExecution | None:
        """Recover one expired running job and its active attempt atomically."""
        if self._session.bind is None:
            raise RuntimeError("job repository session is not bound to an engine")
        dialect = self._session.bind.dialect.name
        if dialect == "sqlite":
            candidate_id = (
                select(BackgroundJobRecord.id)
                .where(*self._expired_job_predicates("sqlite"))
                .order_by(
                    BackgroundJobRecord.lease_expires_at,
                    BackgroundJobRecord.created_at,
                    BackgroundJobRecord.id,
                )
                .limit(1)
                .scalar_subquery()
            )
            result = cast(
                CursorResult[object],
                self._session.execute(
                    update(BackgroundJobRecord)
                    .where(
                        BackgroundJobRecord.id == candidate_id,
                        *self._expired_job_predicates("sqlite"),
                    )
                    .values(status=BackgroundJobRecord.status)
                    .execution_options(synchronize_session=False)
                ),
            )
            if result.rowcount != 1:
                return None
            record = self._session.scalar(
                select(BackgroundJobRecord)
                .where(*self._expired_job_predicates("sqlite"))
                .order_by(
                    BackgroundJobRecord.lease_expires_at,
                    BackgroundJobRecord.created_at,
                    BackgroundJobRecord.id,
                )
                .limit(1)
            )
        elif dialect == "postgresql":
            record = self._session.scalar(
                select(BackgroundJobRecord)
                .where(*self._expired_job_predicates("postgresql"))
                .order_by(
                    BackgroundJobRecord.lease_expires_at,
                    BackgroundJobRecord.created_at,
                    BackgroundJobRecord.id,
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
        else:
            raise RuntimeError(f"unsupported database dialect for lease recovery: {dialect}")
        if record is None:
            return None

        attempt_record = self._session.scalar(
            select(JobAttemptRecord).where(
                JobAttemptRecord.job_id == record.id,
                JobAttemptRecord.attempt_number == record.attempt_count,
                JobAttemptRecord.worker_id == record.worker_id,
                JobAttemptRecord.lease_token == record.lease_token,
                JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                JobAttemptRecord.ended_at.is_(None),
            )
        )
        if attempt_record is None:
            raise StaleLeaseError("expired job has no matching active attempt")

        database_now = self._database_now(dialect)
        next_job, next_attempt = transition(
            to_domain(record), attempt_to_domain(attempt_record), database_now
        )
        is_safe_retry = (
            next_job.status is JobStatus.RETRY_SCHEDULED
            and next_job.recovery_disposition is RecoveryDisposition.SAFE_RETRY
            and next_attempt.outcome is AttemptOutcome.LEASE_EXPIRED
            and next_attempt.retry_decision == "safe_retry_scheduled"
            and next_attempt.next_attempt_at is not None
            and next_job.next_available_at == next_attempt.next_attempt_at
            and next_job.cancel_requested_at is None
        )
        is_exhausted_safe_retry = (
            next_job.status is JobStatus.FAILED
            and next_job.recovery_disposition is RecoveryDisposition.SAFE_RETRY
            and next_attempt.outcome is AttemptOutcome.LEASE_EXPIRED
            and next_attempt.retry_decision == "exhausted"
            and next_attempt.next_attempt_at is None
            and next_job.cancel_requested_at is None
        )
        is_reconciliation = (
            next_job.status is JobStatus.FAILED
            and next_attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
            and next_job.recovery_disposition
            in {RecoveryDisposition.RECONCILE, RecoveryDisposition.MANUAL_INTERVENTION}
            and next_attempt.next_attempt_at is None
        )
        if not (is_safe_retry or is_exhausted_safe_retry or is_reconciliation):
            raise NotImplementedError("expired-lease transition returned an unsupported outcome")

        expired_predicates = self._expired_job_predicates(dialect)
        owner_predicates = (
            BackgroundJobRecord.id == record.id,
            BackgroundJobRecord.worker_id == record.worker_id,
            BackgroundJobRecord.lease_token == record.lease_token,
            *expired_predicates,
        )
        if is_safe_retry or is_exhausted_safe_retry:
            owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_(None),)
        else:
            if next_job.cancel_requested_at is not None:
                owner_predicates += (BackgroundJobRecord.cancel_requested_at.is_not(None),)

        job_result = cast(
            CursorResult[object],
            self._session.execute(
                update(BackgroundJobRecord)
                .where(*owner_predicates)
                .values(
                    status=next_job.status.value,
                    completed_at=next_job.completed_at,
                    next_available_at=next_job.next_available_at,
                    worker_id=next_job.worker_id,
                    lease_token=next_job.lease_token,
                    lease_expires_at=next_job.lease_expires_at,
                    recovery_disposition=next_job.recovery_disposition.value,
                    error_category=next_job.error_category,
                    error_message=next_job.error_message,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        if job_result.rowcount != 1:
            return None

        attempt_result = cast(
            CursorResult[object],
            self._session.execute(
                update(JobAttemptRecord)
                .where(
                    JobAttemptRecord.id == attempt_record.id,
                    JobAttemptRecord.job_id == record.id,
                    JobAttemptRecord.attempt_number == record.attempt_count,
                    JobAttemptRecord.worker_id == record.worker_id,
                    JobAttemptRecord.lease_token == record.lease_token,
                    JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                    JobAttemptRecord.ended_at.is_(None),
                )
                .values(
                    ended_at=next_attempt.ended_at,
                    outcome=next_attempt.outcome.value,
                    error_category=next_attempt.error_category,
                    error_message=next_attempt.error_message,
                    retry_decision=next_attempt.retry_decision,
                    next_attempt_at=next_attempt.next_attempt_at,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        if attempt_result.rowcount != 1:
            raise StaleLeaseError("active attempt changed during expired-lease recovery")
        return JobExecution(next_job, next_attempt)

    def _expired_job_predicates(self, dialect: str) -> tuple[ColumnElement[bool], ...]:
        expiry_is_past = (
            func.julianday(BackgroundJobRecord.lease_expires_at) <= func.julianday("now")
            if dialect == "sqlite"
            else BackgroundJobRecord.lease_expires_at <= func.clock_timestamp()
        )
        active_attempt_exists = exists(
            select(JobAttemptRecord.id).where(
                JobAttemptRecord.job_id == BackgroundJobRecord.id,
                JobAttemptRecord.attempt_number == BackgroundJobRecord.attempt_count,
                JobAttemptRecord.worker_id == BackgroundJobRecord.worker_id,
                JobAttemptRecord.lease_token == BackgroundJobRecord.lease_token,
                JobAttemptRecord.outcome == AttemptOutcome.RUNNING.value,
                JobAttemptRecord.ended_at.is_(None),
            )
        )
        return (
            BackgroundJobRecord.status == JobStatus.RUNNING.value,
            BackgroundJobRecord.lease_token.is_not(None),
            expiry_is_past,
            active_attempt_exists,
        )

    def _lock_owned_sqlite(self, job_id: UUID, worker_id: str, lease_token: UUID) -> bool:
        result = cast(
            CursorResult[object],
            self._session.execute(
                update(BackgroundJobRecord)
                .where(*self._owned_predicates(job_id, worker_id, lease_token, "sqlite"))
                .values(status=BackgroundJobRecord.status)
                .execution_options(synchronize_session=False)
            ),
        )
        return result.rowcount == 1

    def _lock_owned_postgresql(self, job_id: UUID, worker_id: str, lease_token: UUID) -> bool:
        record = self._session.scalar(
            select(BackgroundJobRecord)
            .where(*self._owned_predicates(job_id, worker_id, lease_token, "postgresql"))
            .with_for_update()
        )
        return record is not None

    def _database_now(self, dialect: str) -> datetime:
        if dialect == "sqlite":
            value = self._session.scalar(select(func.strftime("%Y-%m-%d %H:%M:%f", "now")))
            if not isinstance(value, str):
                raise RuntimeError("SQLite did not return a database timestamp")
            return datetime.fromisoformat(value).replace(tzinfo=UTC)
        value = self._session.scalar(select(func.clock_timestamp()))
        if not isinstance(value, datetime):
            raise RuntimeError("PostgreSQL did not return a database timestamp")
        return _as_utc(value)

    def claim_next(
        self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> JobExecution | None:
        """Atomically claim one job and create its first or subsequent attempt.

        The SQLite update is a single conditional statement. PostgreSQL locks
        one eligible row with SKIP LOCKED before updating it. Both paths leave
        commit and rollback to the application Unit of Work.
        """
        if self._session.bind is None:
            raise RuntimeError("job repository session is not bound to an engine")
        dialect = self._session.bind.dialect.name
        if dialect == "sqlite":
            self._session.info["techpulse.sqlite_claim_contention_retry"] = True
            record = self._claim_sqlite(worker_id, lease_token, lease_duration)
            if record is None:
                return None
            attempt = self._create_attempt(record, func.strftime("%Y-%m-%d %H:%M:%f", "now"))
            return JobExecution(to_domain(record), attempt_to_domain(attempt))
        if dialect == "postgresql":
            record = self._claim_postgresql(worker_id, lease_token, lease_duration)
            if record is None:
                return None
            attempt = self._create_attempt(record, func.clock_timestamp())
            return JobExecution(to_domain(record), attempt_to_domain(attempt))
        raise RuntimeError(f"unsupported database dialect for job claiming: {dialect}")

    def _claim_sqlite(
        self, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> BackgroundJobRecord | None:
        eligible = (
            select(BackgroundJobRecord.id)
            .where(
                BackgroundJobRecord.status.in_(
                    [JobStatus.PENDING.value, JobStatus.RETRY_SCHEDULED.value]
                ),
                func.julianday(BackgroundJobRecord.next_available_at) <= func.julianday("now"),
                BackgroundJobRecord.attempt_count < BackgroundJobRecord.max_attempts,
            )
            .order_by(
                BackgroundJobRecord.next_available_at,
                BackgroundJobRecord.created_at,
                BackgroundJobRecord.id,
            )
            .limit(1)
            .scalar_subquery()
        )
        lease_expiry = func.strftime(
            "%Y-%m-%d %H:%M:%f",
            "now",
            func.printf("+%f seconds", lease_duration.total_seconds()),
        )
        statement = (
            update(BackgroundJobRecord)
            .where(
                BackgroundJobRecord.id == eligible,
                BackgroundJobRecord.status.in_(
                    [JobStatus.PENDING.value, JobStatus.RETRY_SCHEDULED.value]
                ),
                func.julianday(BackgroundJobRecord.next_available_at) <= func.julianday("now"),
                BackgroundJobRecord.attempt_count < BackgroundJobRecord.max_attempts,
            )
            .values(
                status=JobStatus.RUNNING.value,
                worker_id=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_expiry,
                attempt_count=BackgroundJobRecord.attempt_count + 1,
            )
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult[object], self._session.execute(statement))
        if result.rowcount != 1:
            return None
        record = self._session.scalar(
            select(BackgroundJobRecord).where(BackgroundJobRecord.lease_token == lease_token)
        )
        if record is None:
            raise RuntimeError("claimed job could not be loaded by its lease token")
        self._session.refresh(record)
        return record

    def _claim_postgresql(
        self, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> BackgroundJobRecord | None:
        record = self._session.scalar(
            select(BackgroundJobRecord)
            .where(
                BackgroundJobRecord.status.in_(
                    [JobStatus.PENDING.value, JobStatus.RETRY_SCHEDULED.value]
                ),
                BackgroundJobRecord.next_available_at <= func.clock_timestamp(),
                BackgroundJobRecord.attempt_count < BackgroundJobRecord.max_attempts,
            )
            .order_by(
                BackgroundJobRecord.next_available_at,
                BackgroundJobRecord.created_at,
                BackgroundJobRecord.id,
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if record is None:
            return None
        duration = bindparam("lease_duration", value=lease_duration, type_=Interval())
        record.status = JobStatus.RUNNING.value
        record.worker_id = worker_id
        record.lease_token = lease_token
        record.lease_expires_at = func.clock_timestamp() + duration
        record.attempt_count += 1
        self._session.flush()
        self._session.refresh(record)
        return record

    def _create_attempt(
        self, record: BackgroundJobRecord, started_at_expression: object
    ) -> JobAttemptRecord:
        attempt = JobAttemptRecord(
            job_id=record.id,
            attempt_number=record.attempt_count,
            worker_id=record.worker_id,
            lease_token=record.lease_token,
            started_at=cast(datetime, started_at_expression),
            outcome=AttemptOutcome.RUNNING.value,
        )
        self._session.add(attempt)
        self._session.flush()
        self._session.refresh(attempt)
        return attempt

    def enqueue_or_get(self, job: BackgroundJob) -> BackgroundJob:
        if job.idempotency_key is not None:
            existing = self._find(job.job_type, job.idempotency_key)
            if existing is not None:
                return to_domain(existing)

        record = BackgroundJobRecord(
            id=job.id,
            job_type=job.job_type,
            status=job.status.value,
            payload=serialize_job_payload(job.payload),
            created_at=job.created_at,
            scheduled_at=job.scheduled_at,
            next_available_at=job.next_available_at,
            max_attempts=job.max_attempts,
            idempotency_key=job.idempotency_key,
            request_fingerprint=job.request_fingerprint,
            correlation_id=job.correlation_id,
        )
        try:
            self._ensure_outer_sqlite_transaction()
            with self._session.begin_nested():
                self._session.add(record)
                self._session.flush()
        except IntegrityError:
            if job.idempotency_key is None:
                raise
            existing = self._find(job.job_type, job.idempotency_key)
            if existing is None:
                raise
            return to_domain(existing)
        return to_domain(record)

    def _ensure_outer_sqlite_transaction(self) -> None:
        """Make savepoint rollback nest inside a real SQLite transaction."""
        connection = self._session.connection()
        if connection.dialect.name != "sqlite":
            return
        driver_connection = connection.connection.driver_connection
        if driver_connection is None:
            raise RuntimeError("SQLite connection has no underlying driver connection")
        if not driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN")

    def _find(self, job_type: str, idempotency_key: str) -> BackgroundJobRecord | None:
        statement = select(BackgroundJobRecord).where(
            BackgroundJobRecord.job_type == job_type,
            BackgroundJobRecord.idempotency_key == idempotency_key,
        )
        return self._session.scalar(statement)
