from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Literal, Self, cast
from uuid import UUID, uuid4

import pytest

from techpulse.application.job_lifecycle import (
    AcknowledgeJobCancellation,
    ClaimJob,
    CompleteJobSuccessfully,
    JobExecution,
    JobLifecycleRepository,
    JobNotFoundError,
    JobTransition,
    OwnedTransition,
    RecordPermanentFailure,
    RecordRetryableFailure,
    RecoverExpiredLease,
    RenewJobLease,
    RequestJobCancellation,
    RetryableClaimContention,
    StaleLeaseError,
)
from techpulse.domain.job_retry import RetryPolicy
from techpulse.domain.jobs import (
    AttemptOutcome,
    BackgroundJob,
    JobStatus,
    RecoveryDisposition,
)

DATABASE_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def make_running_execution(
    *,
    max_attempts: int = 3,
    recovery_disposition: RecoveryDisposition = RecoveryDisposition.NONE,
) -> JobExecution:
    job = BackgroundJob(
        job_type="unit-test",
        payload={},
        created_at=DATABASE_NOW,
        scheduled_at=DATABASE_NOW,
        next_available_at=DATABASE_NOW,
        max_attempts=max_attempts,
        recovery_disposition=recovery_disposition,
    )
    running, attempt = job.claim(
        worker_id="worker-a",
        lease_token=uuid4(),
        now=DATABASE_NOW,
        lease_expires_at=DATABASE_NOW + timedelta(seconds=60),
    )
    return JobExecution(running, attempt)


def current_token(execution: JobExecution) -> UUID:
    token = execution.job.lease_token
    assert token is not None
    return token


class FakeRepository:
    """Application test double; it does not model database concurrency."""

    def __init__(self, execution: JobExecution | None = None) -> None:
        self.execution = execution
        self.claim_result: JobExecution | None = None
        self.renew_result = True
        self.expired_result = True
        self.raise_transition: BaseException | None = None
        self.calls: list[tuple[str, object]] = []
        self.database_now = DATABASE_NOW

    def claim_next(
        self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
    ) -> JobExecution | None:
        self.calls.append(("claim", (worker_id, lease_token, lease_duration)))
        return self.claim_result

    def renew_lease(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        lease_duration: timedelta,
    ) -> bool:
        self.calls.append(("renew", (job_id, worker_id, lease_token, lease_duration)))
        return self.renew_result

    def transition_owned(
        self,
        *,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        transition: OwnedTransition,
    ) -> JobExecution:
        self.calls.append(("owned_transition", (job_id, worker_id, lease_token)))
        if self.raise_transition is not None:
            raise self.raise_transition
        if self.execution is None:
            raise JobNotFoundError("job not found")
        if (
            self.execution.job.id != job_id
            or self.execution.job.worker_id != worker_id
            or self.execution.job.lease_token != lease_token
        ):
            raise StaleLeaseError("lease ownership mismatch")
        next_job, next_attempt = transition(
            self.execution.job, self.execution.attempt, self.database_now
        )
        self.execution = JobExecution(next_job, next_attempt)
        return self.execution

    def transition_job(self, *, job_id: UUID, transition: JobTransition) -> BackgroundJob:
        self.calls.append(("job_transition", job_id))
        if self.execution is None or self.execution.job.id != job_id:
            raise JobNotFoundError("job not found")
        job = transition(self.execution.job, self.database_now)
        self.execution = JobExecution(job, self.execution.attempt)
        return job

    def recover_one_expired(self, *, transition: OwnedTransition) -> JobExecution | None:
        self.calls.append(("recover", None))
        if not self.expired_result or self.execution is None:
            return None
        job, attempt = transition(self.execution.job, self.execution.attempt, self.database_now)
        self.execution = JobExecution(job, attempt)
        return self.execution


class FakeUnitOfWork:
    def __init__(self, repository: FakeRepository) -> None:
        self.jobs: JobLifecycleRepository | None = repository
        self.entered = False
        self.exited = False
        self.exit_error: type[BaseException] | None = None

    def __enter__(self) -> Self:
        self.entered = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        self.exited = True
        self.exit_error = exc_type
        return False


class FakeFactory:
    def __init__(self, repository: FakeRepository) -> None:
        self.repository = repository
        self.units: list[FakeUnitOfWork] = []

    def __call__(self) -> FakeUnitOfWork:
        unit = FakeUnitOfWork(self.repository)
        self.units.append(unit)
        return unit


def test_claim_uses_one_uow_and_passes_worker_fresh_token_and_lease_duration() -> None:
    repository = FakeRepository()
    token = uuid4()
    job = BackgroundJob(
        job_type="unit-test",
        payload={},
        created_at=DATABASE_NOW,
        scheduled_at=DATABASE_NOW,
        next_available_at=DATABASE_NOW,
    )
    claimed_job, attempt = job.claim(
        worker_id="worker-b",
        lease_token=token,
        now=DATABASE_NOW,
        lease_expires_at=DATABASE_NOW + timedelta(seconds=60),
    )
    claimed = JobExecution(claimed_job, attempt)
    repository.claim_result = claimed
    factory = FakeFactory(repository)

    result = ClaimJob(factory, lease_seconds=60, token_factory=lambda: token)("worker-b")

    assert result is claimed
    assert len(factory.units) == 1
    assert factory.units[0].entered
    assert factory.units[0].exited
    assert factory.units[0].exit_error is None
    assert result.job.lease_token == token
    assert repository.calls == [("claim", ("worker-b", token, timedelta(seconds=60)))]


def test_claim_generates_a_new_token_for_each_separate_operation() -> None:
    repository = FakeRepository()
    repository.claim_result = make_running_execution()
    factory = FakeFactory(repository)
    claim_job = ClaimJob(factory)

    claim_job("worker-a")
    claim_job("worker-a")

    tokens = [cast(tuple[str, UUID, timedelta], call[1])[1] for call in repository.calls]
    assert len(factory.units) == 2
    assert len(set(tokens)) == 2


def test_claim_retries_contention_with_a_fresh_unit_of_work() -> None:
    class ContendingRepository(FakeRepository):
        remaining_contentions = 1

        def claim_next(
            self, *, worker_id: str, lease_token: UUID, lease_duration: timedelta
        ) -> JobExecution | None:
            if self.remaining_contentions:
                self.remaining_contentions -= 1
                raise RetryableClaimContention("sqlite busy")
            return super().claim_next(
                worker_id=worker_id,
                lease_token=lease_token,
                lease_duration=lease_duration,
            )

    repository = ContendingRepository()
    expected = make_running_execution()
    repository.claim_result = expected
    factory = FakeFactory(repository)
    delays: list[float] = []

    result = ClaimJob(
        factory,
        contention_retries=2,
        contention_backoff_seconds=0.05,
        sleeper=delays.append,
    )("worker-a")

    assert result is expected
    assert len(factory.units) == 2
    assert factory.units[0].exit_error is RetryableClaimContention
    assert factory.units[1].exit_error is None
    assert delays == [0.05]


def test_renewal_passes_exact_owner_and_stops_when_repository_rejects_it() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)
    repository.renew_result = False
    factory = FakeFactory(repository)

    result = RenewJobLease(factory, lease_seconds=60)(
        execution.job.id, "worker-a", current_token(execution)
    )

    assert result is False
    assert repository.calls == [
        (
            "renew",
            (
                execution.job.id,
                "worker-a",
                current_token(execution),
                timedelta(seconds=60),
            ),
        )
    ]
    assert len(factory.units) == 1


def test_successful_completion_uses_domain_transition_and_current_owner() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)
    factory = FakeFactory(repository)

    result = CompleteJobSuccessfully(factory)(
        execution.job.id, "worker-a", current_token(execution)
    )

    assert result.job.status is JobStatus.SUCCEEDED
    assert result.attempt.outcome is AttemptOutcome.SUCCEEDED
    assert repository.calls == [
        ("owned_transition", (execution.job.id, "worker-a", execution.job.lease_token))
    ]
    assert factory.units[0].exit_error is None


def test_permanent_failure_uses_domain_transition_and_preserves_error_category() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)

    result = RecordPermanentFailure(FakeFactory(repository))(
        execution.job.id,
        "worker-a",
        current_token(execution),
        error_category="permanent_input",
    )

    assert result.job.status is JobStatus.FAILED
    assert result.attempt.outcome is AttemptOutcome.PERMANENT_FAILURE
    assert result.job.error_category == "permanent_input"


def test_retryable_failure_uses_database_time_and_injected_retry_policy() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)
    policy = RetryPolicy(
        clock=lambda: pytest.fail("application clock must not be used"), random_source=lambda: 0.0
    )

    result = RecordRetryableFailure(FakeFactory(repository), policy)(
        execution.job.id, "worker-a", current_token(execution)
    )

    expected_retry_at = DATABASE_NOW + timedelta(seconds=2.5)
    assert result.job.status is JobStatus.RETRY_SCHEDULED
    assert result.job.next_available_at == expected_retry_at
    assert result.attempt.next_attempt_at == expected_retry_at
    assert result.attempt.retry_decision == "scheduled"


def test_retryable_failure_exhaustion_does_not_request_another_delay() -> None:
    execution = make_running_execution(max_attempts=1)
    repository = FakeRepository(execution)
    policy = RetryPolicy(random_source=lambda: pytest.fail("exhausted attempts need no jitter"))

    result = RecordRetryableFailure(FakeFactory(repository), policy)(
        execution.job.id, "worker-a", current_token(execution)
    )

    assert result.job.status is JobStatus.FAILED
    assert result.attempt.retry_decision == "exhausted"
    assert result.attempt.next_attempt_at is None


def test_retryable_failure_with_cancellation_requires_reconciliation() -> None:
    execution = make_running_execution()
    requested = execution.job.request_cancellation(DATABASE_NOW)
    repository = FakeRepository(JobExecution(requested, execution.attempt))
    policy = RetryPolicy(random_source=lambda: pytest.fail("uncertain job must not jitter"))

    result = RecordRetryableFailure(FakeFactory(repository), policy)(
        requested.id, "worker-a", current_token(execution)
    )

    assert result.job.status is JobStatus.FAILED
    assert result.job.recovery_disposition is RecoveryDisposition.RECONCILE
    assert result.job.attempt_count == 1
    assert result.job.lease_token is None
    assert result.attempt.id == execution.attempt.id
    assert result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
    assert result.attempt.retry_decision == "reconcile_after_cancellation"
    assert result.attempt.next_attempt_at is None
    assert repository.calls == [
        (
            "owned_transition",
            (requested.id, "worker-a", current_token(execution)),
        )
    ]


def test_cancellation_request_transitions_job_without_running_handler_work() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)
    factory = FakeFactory(repository)

    result = RequestJobCancellation(factory)(execution.job.id)

    assert result.status is JobStatus.RUNNING
    assert result.cancel_requested_at == DATABASE_NOW
    assert factory.units[0].exit_error is None
    assert repository.calls == [("job_transition", execution.job.id)]


def test_cancellation_acknowledgement_requires_owner_and_updates_attempt() -> None:
    execution = make_running_execution()
    requested = execution.job.request_cancellation(DATABASE_NOW)
    repository = FakeRepository(JobExecution(requested, execution.attempt))

    result = AcknowledgeJobCancellation(FakeFactory(repository))(
        requested.id, "worker-a", current_token(execution)
    )

    assert result.job.status is JobStatus.CANCELLED
    assert result.attempt.outcome is AttemptOutcome.CANCELLED


@pytest.mark.parametrize(
    ("disposition", "expected_status", "expected_disposition", "expected_outcome"),
    [
        (
            RecoveryDisposition.NONE,
            JobStatus.FAILED,
            RecoveryDisposition.RECONCILE,
            AttemptOutcome.RECONCILIATION_REQUIRED,
        ),
        (
            RecoveryDisposition.RECONCILE,
            JobStatus.FAILED,
            RecoveryDisposition.RECONCILE,
            AttemptOutcome.RECONCILIATION_REQUIRED,
        ),
        (
            RecoveryDisposition.MANUAL_INTERVENTION,
            JobStatus.FAILED,
            RecoveryDisposition.MANUAL_INTERVENTION,
            AttemptOutcome.RECONCILIATION_REQUIRED,
        ),
        (
            RecoveryDisposition.SAFE_RETRY,
            JobStatus.RETRY_SCHEDULED,
            RecoveryDisposition.SAFE_RETRY,
            AttemptOutcome.LEASE_EXPIRED,
        ),
    ],
)
def test_recovery_orchestrates_domain_disposition_and_retry_policy(
    disposition: RecoveryDisposition,
    expected_status: JobStatus,
    expected_disposition: RecoveryDisposition,
    expected_outcome: AttemptOutcome,
) -> None:
    execution = make_running_execution(recovery_disposition=disposition)
    repository = FakeRepository(execution)
    repository.database_now = DATABASE_NOW + timedelta(seconds=60)
    policy = RetryPolicy(random_source=lambda: 0.0)

    result = RecoverExpiredLease(FakeFactory(repository), policy)()

    assert result is not None
    assert result.job.status is expected_status
    assert result.job.recovery_disposition is expected_disposition
    assert result.attempt.outcome is expected_outcome
    if disposition is RecoveryDisposition.SAFE_RETRY:
        assert result.job.next_available_at == DATABASE_NOW + timedelta(seconds=62.5)


def test_recovery_with_pending_cancellation_does_not_schedule_retry() -> None:
    execution = make_running_execution(recovery_disposition=RecoveryDisposition.SAFE_RETRY)
    requested = execution.job.request_cancellation(DATABASE_NOW - timedelta(seconds=1))
    repository = FakeRepository(JobExecution(requested, execution.attempt))
    repository.database_now = DATABASE_NOW + timedelta(seconds=60)
    policy = RetryPolicy(random_source=lambda: pytest.fail("cancelled recovery must not jitter"))

    result = RecoverExpiredLease(FakeFactory(repository), policy)()

    assert result is not None
    assert result.job.status is JobStatus.FAILED
    assert result.job.recovery_disposition is RecoveryDisposition.RECONCILE
    assert result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED


def test_stale_lease_error_propagates_and_uow_receives_exception_for_rollback() -> None:
    execution = make_running_execution()
    repository = FakeRepository(execution)
    repository.raise_transition = StaleLeaseError("lease lost")
    factory = FakeFactory(repository)

    with pytest.raises(StaleLeaseError, match="lease lost"):
        CompleteJobSuccessfully(factory)(execution.job.id, "worker-a", current_token(execution))

    assert len(factory.units) == 1
    assert factory.units[0].exit_error is StaleLeaseError


def test_missing_job_error_propagates_through_fresh_unit_of_work() -> None:
    repository = FakeRepository()
    factory = FakeFactory(repository)

    with pytest.raises(JobNotFoundError):
        RequestJobCancellation(factory)(uuid4())

    assert len(factory.units) == 1
    assert factory.units[0].exit_error is JobNotFoundError


def test_no_eligible_job_returns_none_and_closes_uow() -> None:
    factory = FakeFactory(FakeRepository())

    assert ClaimJob(factory)("worker-a") is None
    assert len(factory.units) == 1
    assert factory.units[0].exit_error is None


@pytest.mark.parametrize("lease_seconds", [0, float("nan"), float("inf")])
def test_claim_rejects_invalid_lease_duration(lease_seconds: float) -> None:
    with pytest.raises(ValueError, match="lease_seconds must be finite and positive"):
        ClaimJob(FakeFactory(FakeRepository()), lease_seconds=lease_seconds)
