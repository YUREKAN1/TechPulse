"""Application use cases and persistence contracts for job lifecycle operations.

Steps 4.3A–4.3E implement the job claim, lease renewal, owned outcomes, and
expired-lease recovery persistence paths. Worker execution is coordinated by
the application worker runner without holding a Unit of Work during handlers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from time import sleep
from typing import Protocol
from uuid import UUID, uuid4

from techpulse.application.unit_of_work import UnitOfWork
from techpulse.domain.job_retry import RetryPolicy
from techpulse.domain.jobs import BackgroundJob, JobAttempt, RecoveryDisposition


class JobNotFoundError(LookupError):
    """Raised when a lifecycle operation references an unknown job."""


class StaleLeaseError(RuntimeError):
    """Raised when a lease-sensitive operation no longer owns the job."""


class RetryableClaimContention(RuntimeError):
    """A bounded retryable SQLite lock conflict while claiming a job."""


@dataclass(frozen=True, slots=True)
class JobExecution:
    """A job and its current or newly created attempt."""

    job: BackgroundJob
    attempt: JobAttempt


OwnedTransition = Callable[[BackgroundJob, JobAttempt, datetime], tuple[BackgroundJob, JobAttempt]]
JobTransition = Callable[[BackgroundJob, datetime], BackgroundJob]


class JobLifecycleRepository(Protocol):
    """Persistence port; methods must not commit or roll back independently.

    Timestamps supplied to transition callbacks must come from the database
    clock. Lease expiry predicates and conditional writes must also be checked
    with database time inside the same transaction. SQLite and PostgreSQL
    implementations apply each supported lifecycle mutation. Transition
    callbacks are limited to pure domain changes; external handler work must
    happen outside a Unit of Work.
    """

    def claim_next(
        self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> JobExecution | None:
        """Atomically claim one job and create its attempt; token is fresh per claim."""
        ...

    def renew_lease(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        lease_duration: timedelta,
    ) -> bool:
        """Renew only a current, unexpired, uncancelled lease without rotating its token."""
        ...

    def transition_owned(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        transition: OwnedTransition,
    ) -> JobExecution:
        """Apply and persist a transition under a current, unexpired owner fence.

        Job and attempt writes must be atomic. A missing, expired, or mismatched
        owner raises ``StaleLeaseError`` without changing either record.
        """
        ...

    def transition_job(self, *, job_id: UUID, transition: JobTransition) -> BackgroundJob:
        """Serialize a non-owner job transition such as a cancellation request."""
        ...

    def recover_one_expired(self, *, transition: OwnedTransition) -> JobExecution | None:
        """Recover one expired lease using DB time and a conditional ownership fence."""
        ...


class ClaimRepository(Protocol):
    def claim_next(
        self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> JobExecution | None: ...


class ClaimUnitOfWork(UnitOfWork, Protocol):
    @property
    def jobs(self) -> ClaimRepository | None: ...


class RenewRepository(Protocol):
    def renew_lease(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        lease_duration: timedelta,
    ) -> bool: ...


class RenewUnitOfWork(UnitOfWork, Protocol):
    @property
    def jobs(self) -> RenewRepository | None: ...


class JobLifecycleUnitOfWork(UnitOfWork, Protocol):
    @property
    def jobs(self) -> JobLifecycleRepository | None: ...


ClaimUnitOfWorkFactory = Callable[[], ClaimUnitOfWork]
RenewUnitOfWorkFactory = Callable[[], RenewUnitOfWork]
UnitOfWorkFactory = Callable[[], JobLifecycleUnitOfWork]


def _repository(unit_of_work: JobLifecycleUnitOfWork) -> JobLifecycleRepository:
    if unit_of_work.jobs is None:
        raise RuntimeError("unit of work did not initialize its job repository")
    return unit_of_work.jobs


def _require_worker_id(worker_id: str) -> None:
    if not worker_id.strip():
        raise ValueError("worker_id must not be empty")


def _require_positive_duration(name: str, seconds: float) -> timedelta:
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return timedelta(seconds=seconds)


class ClaimJob:
    """Claim one eligible job; persistence must create job and attempt atomically."""

    def __init__(
        self,
        unit_of_work_factory: ClaimUnitOfWorkFactory,
        *,
        lease_seconds: float = 60,
        token_factory: Callable[[], UUID] = uuid4,
        contention_retries: int = 2,
        contention_backoff_seconds: float = 0.05,
        sleeper: Callable[[float], None] = sleep,
    ) -> None:
        if (
            isinstance(contention_retries, bool)
            or not isinstance(contention_retries, int)
            or contention_retries < 0
        ):
            raise ValueError("contention_retries must be non-negative")
        if not isfinite(contention_backoff_seconds) or contention_backoff_seconds < 0:
            raise ValueError("contention_backoff_seconds must be finite and non-negative")
        self._unit_of_work_factory = unit_of_work_factory
        self._lease_duration = _require_positive_duration("lease_seconds", lease_seconds)
        self._token_factory = token_factory
        self._contention_retries = contention_retries
        self._contention_backoff_seconds = contention_backoff_seconds
        self._sleeper = sleeper

    def __call__(self, worker_id: str) -> JobExecution | None:
        _require_worker_id(worker_id)
        for retry_index in range(self._contention_retries + 1):
            try:
                with self._unit_of_work_factory() as unit_of_work:
                    if unit_of_work.jobs is None:
                        raise RuntimeError("unit of work did not initialize its job repository")
                    return unit_of_work.jobs.claim_next(
                        worker_id=worker_id,
                        lease_token=self._token_factory(),
                        lease_duration=self._lease_duration,
                    )
            except RetryableClaimContention:
                if retry_index >= self._contention_retries:
                    raise
                self._sleeper(self._contention_backoff_seconds * (2**retry_index))
        raise AssertionError("claim retry loop ended unexpectedly")


class RenewJobLease:
    """Extend the current lease; a false result means lost ownership or cancellation."""

    def __init__(
        self, unit_of_work_factory: RenewUnitOfWorkFactory, *, lease_seconds: float = 60
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._lease_duration = _require_positive_duration("lease_seconds", lease_seconds)

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> bool:
        _require_worker_id(worker_id)
        with self._unit_of_work_factory() as unit_of_work:
            if unit_of_work.jobs is None:
                raise RuntimeError("unit of work did not initialize its job repository")
            return unit_of_work.jobs.renew_lease(
                job_id=job_id,
                worker_id=worker_id,
                lease_token=lease_token,
                lease_duration=self._lease_duration,
            )


class CompleteJobSuccessfully:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution:
        _require_worker_id(worker_id)

        def transition(
            job: BackgroundJob, attempt: JobAttempt, database_now: datetime
        ) -> tuple[BackgroundJob, JobAttempt]:
            return job.complete_success(attempt, database_now)

        return _owned_transition(
            self._unit_of_work_factory, job_id, worker_id, lease_token, transition
        )


class RecordPermanentFailure:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def __call__(
        self,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> JobExecution:
        _require_worker_id(worker_id)

        def transition(
            job: BackgroundJob, attempt: JobAttempt, database_now: datetime
        ) -> tuple[BackgroundJob, JobAttempt]:
            return job.fail_permanently(
                attempt,
                database_now,
                error_category=error_category,
                error_message=error_message,
            )

        return _owned_transition(
            self._unit_of_work_factory, job_id, worker_id, lease_token, transition
        )


class RecordRetryableFailure:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory, retry_policy: RetryPolicy) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._retry_policy = retry_policy

    def __call__(
        self,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> JobExecution:
        _require_worker_id(worker_id)

        def transition(
            job: BackgroundJob, attempt: JobAttempt, database_now: datetime
        ) -> tuple[BackgroundJob, JobAttempt]:
            if job.cancel_requested_at is not None:
                return job.fail_with_reconciliation(
                    attempt,
                    database_now,
                    error_category=error_category,
                    error_message=error_message,
                )
            next_attempt_at = None
            if job.attempt_count < job.max_attempts:
                next_attempt_at = database_now + self._retry_policy.delay_for_attempt(
                    attempt.attempt_number
                )
            return job.fail_retryably(
                attempt,
                database_now,
                next_attempt_at=next_attempt_at,
                error_category=error_category,
                error_message=error_message,
            )

        return _owned_transition(
            self._unit_of_work_factory, job_id, worker_id, lease_token, transition
        )


class RequestJobCancellation:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def __call__(self, job_id: UUID) -> BackgroundJob:
        with self._unit_of_work_factory() as unit_of_work:
            return _repository(unit_of_work).transition_job(
                job_id=job_id,
                transition=lambda job, database_now: job.request_cancellation(database_now),
            )


class AcknowledgeJobCancellation:
    def __init__(self, unit_of_work_factory: UnitOfWorkFactory) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution:
        _require_worker_id(worker_id)

        def transition(
            job: BackgroundJob, attempt: JobAttempt, database_now: datetime
        ) -> tuple[BackgroundJob, JobAttempt]:
            return job.acknowledge_cancellation(attempt, database_now)

        return _owned_transition(
            self._unit_of_work_factory, job_id, worker_id, lease_token, transition
        )


class RecoverExpiredLease:
    """Recover one expired lease using database time and the approved retry policy."""

    def __init__(self, unit_of_work_factory: UnitOfWorkFactory, retry_policy: RetryPolicy) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._retry_policy = retry_policy

    def __call__(self) -> JobExecution | None:
        def transition(
            job: BackgroundJob, attempt: JobAttempt, database_now: datetime
        ) -> tuple[BackgroundJob, JobAttempt]:
            next_attempt_at = None
            if (
                job.cancel_requested_at is None
                and job.recovery_disposition is RecoveryDisposition.SAFE_RETRY
                and job.attempt_count < job.max_attempts
            ):
                next_attempt_at = database_now + self._retry_policy.delay_for_attempt(
                    attempt.attempt_number
                )
            return job.recover_expired_lease(
                attempt,
                database_now,
                next_attempt_at=next_attempt_at,
            )

        with self._unit_of_work_factory() as unit_of_work:
            return _repository(unit_of_work).recover_one_expired(transition=transition)


def _owned_transition(
    unit_of_work_factory: UnitOfWorkFactory,
    job_id: UUID,
    worker_id: str,
    lease_token: UUID,
    transition: OwnedTransition,
) -> JobExecution:
    with unit_of_work_factory() as unit_of_work:
        return _repository(unit_of_work).transition_owned(
            job_id=job_id,
            worker_id=worker_id,
            lease_token=lease_token,
            transition=transition,
        )
