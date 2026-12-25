from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

import pytest

from techpulse.domain.job_retry import RetryPolicy
from techpulse.domain.jobs import (
    AttemptOutcome,
    BackgroundJob,
    JobAttempt,
    JobStatus,
    JobTransitionError,
    RecoveryDisposition,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def make_job(*, max_attempts: int = 5, available_at: datetime = NOW) -> BackgroundJob:
    return BackgroundJob(
        job_type="domain-test",
        payload={},
        created_at=NOW,
        scheduled_at=NOW,
        next_available_at=available_at,
        max_attempts=max_attempts,
    )


def claim(job: BackgroundJob, *, now: datetime = NOW) -> tuple[BackgroundJob, JobAttempt]:
    return job.claim(
        worker_id="worker-a",
        lease_token=uuid4(),
        now=now,
        lease_expires_at=now + timedelta(seconds=60),
    )


def test_domain_job_defaults_and_uuidv4() -> None:
    job = BackgroundJob(
        job_type="test",
        payload={},
        created_at=datetime.now(UTC),
        scheduled_at=datetime.now(UTC),
        next_available_at=datetime.now(UTC),
    )

    assert job.id.version == 4
    assert job.status is JobStatus.PENDING
    assert job.recovery_disposition is RecoveryDisposition.NONE
    assert job.attempt_count == 0


@pytest.mark.parametrize(
    ("job_type", "attempt_count", "max_attempts", "idempotency_key"),
    [
        (" ", 0, 1, None),
        ("job", -1, 1, None),
        ("job", 2, 1, None),
        ("job", 0, 0, None),
        ("job", 0, 1, " "),
    ],
)
def test_domain_job_rejects_invalid_values(
    job_type: str, attempt_count: int, max_attempts: int, idempotency_key: str | None
) -> None:
    with pytest.raises(ValueError):
        BackgroundJob(
            job_type=job_type,
            payload={},
            created_at=datetime.now(UTC),
            scheduled_at=datetime.now(UTC),
            next_available_at=datetime.now(UTC),
            attempt_count=attempt_count,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
        )


def test_domain_attempt_rejects_nonpositive_attempt_number() -> None:
    with pytest.raises(ValueError, match="attempt_number must be positive"):
        JobAttempt(
            job_id=uuid4(),
            attempt_number=0,
            worker_id=None,
            lease_token=None,
            started_at=datetime.now(UTC),
        )


def test_domain_attempt_defaults_to_running() -> None:
    attempt = JobAttempt(
        job_id=uuid4(),
        attempt_number=1,
        worker_id="worker-1",
        lease_token=uuid4(),
        started_at=datetime.now(UTC),
    )

    assert attempt.id.version == 4
    assert attempt.outcome is AttemptOutcome.RUNNING


def test_domain_job_accepts_maximum_job_type_and_idempotency_lengths() -> None:
    job = BackgroundJob(
        job_type="j" * 120,
        payload={},
        created_at=datetime.now(UTC),
        scheduled_at=datetime.now(UTC),
        next_available_at=datetime.now(UTC),
        idempotency_key="k" * 255,
    )
    assert len(job.job_type) == 120
    assert job.idempotency_key is not None
    assert len(job.idempotency_key) == 255


@pytest.mark.parametrize(
    ("job_type", "idempotency_key", "message"),
    [
        ("j" * 121, None, "job_type must be at most 120 characters"),
        ("valid", "k" * 256, "idempotency_key must be at most 255 characters"),
        ("  ", None, "job_type must not be empty"),
        ("valid", "  ", "idempotency_key must not be empty"),
    ],
)
def test_domain_job_rejects_invalid_string_lengths_and_blank_values(
    job_type: str, idempotency_key: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        BackgroundJob(
            job_type=job_type,
            payload={},
            created_at=datetime.now(UTC),
            scheduled_at=datetime.now(UTC),
            next_available_at=datetime.now(UTC),
            idempotency_key=idempotency_key,
        )


def test_claim_transitions_eligible_job_and_creates_numbered_attempt() -> None:
    running, attempt = claim(make_job())

    assert running.status is JobStatus.RUNNING
    assert running.attempt_count == 1
    assert running.worker_id == attempt.worker_id == "worker-a"
    assert running.lease_token == attempt.lease_token
    assert attempt.attempt_number == 1


@pytest.mark.parametrize(
    "job",
    [
        make_job(available_at=NOW + timedelta(seconds=1)),
        make_job(max_attempts=1).claim(
            worker_id="worker-a",
            lease_token=uuid4(),
            now=NOW,
            lease_expires_at=NOW + timedelta(seconds=60),
        )[0],
    ],
)
def test_claim_rejects_not_due_or_exhausted_jobs(job: BackgroundJob) -> None:
    with pytest.raises(JobTransitionError):
        claim(job)


def test_claim_rejects_naive_time_and_blank_worker() -> None:
    with pytest.raises(JobTransitionError, match="now must include a timezone"):
        make_job().claim(
            worker_id="worker-a",
            lease_token=uuid4(),
            now=datetime(2026, 1, 1),
            lease_expires_at=NOW + timedelta(seconds=60),
        )
    with pytest.raises(JobTransitionError, match="worker_id must not be empty"):
        make_job().claim(
            worker_id=" ",
            lease_token=uuid4(),
            now=NOW,
            lease_expires_at=NOW + timedelta(seconds=60),
        )


@pytest.mark.parametrize(
    ("attempt_number", "random_value", "expected_seconds"),
    [(1, 0.0, 2.5), (1, 1.0, 5.0), (3, 0.5, 15.0), (20, 0.0, 150.0)],
)
def test_retry_policy_uses_capped_equal_jitter(
    attempt_number: int, random_value: float, expected_seconds: float
) -> None:
    policy = RetryPolicy(random_source=lambda: random_value)

    assert policy.delay_for_attempt(attempt_number) == timedelta(seconds=expected_seconds)


def test_retry_policy_uses_injected_clock_and_random_source() -> None:
    policy = RetryPolicy(clock=lambda: NOW, random_source=lambda: 0.25)

    assert policy.next_available_at(1) == NOW + timedelta(seconds=3.125)


def test_retry_policy_rejects_invalid_attempt_and_random_output() -> None:
    with pytest.raises(ValueError, match="attempt_number must be positive"):
        RetryPolicy().delay_for_attempt(0)
    with pytest.raises(ValueError, match="random source"):
        RetryPolicy(random_source=lambda: 1.1).delay_for_attempt(1)


def test_retryable_failure_schedules_retry_and_preserves_attempt_history() -> None:
    running, attempt = claim(make_job(max_attempts=2))
    next_at = NOW + timedelta(seconds=5)

    retry_job, finished_attempt = running.fail_retryably(
        attempt, NOW + timedelta(seconds=1), next_attempt_at=next_at
    )

    assert retry_job.status is JobStatus.RETRY_SCHEDULED
    assert retry_job.next_available_at == next_at
    assert retry_job.attempt_count == 1
    assert retry_job.lease_token is None
    assert finished_attempt.outcome is AttemptOutcome.RETRYABLE_FAILURE
    assert finished_attempt.retry_decision == "scheduled"


def test_final_retryable_failure_exhausts_job_without_scheduling_again() -> None:
    running, attempt = claim(make_job(max_attempts=1))

    failed_job, finished_attempt = running.fail_retryably(
        attempt, NOW + timedelta(seconds=1), next_attempt_at=None
    )

    assert failed_job.status is JobStatus.FAILED
    assert failed_job.completed_at == NOW + timedelta(seconds=1)
    assert finished_attempt.outcome is AttemptOutcome.RETRYABLE_FAILURE
    assert finished_attempt.retry_decision == "exhausted"
    assert finished_attempt.next_attempt_at is None


def test_attempt_rejects_retry_time_for_nonretryable_outcome() -> None:
    _, attempt = claim(make_job())

    with pytest.raises(JobTransitionError, match="only retryable outcomes"):
        attempt.finish(
            AttemptOutcome.SUCCEEDED,
            NOW + timedelta(seconds=1),
            next_attempt_at=NOW + timedelta(seconds=2),
        )


def test_permanent_failure_is_terminal_and_cannot_be_retried() -> None:
    running, attempt = claim(make_job())

    failed_job, finished_attempt = running.fail_permanently(
        attempt, NOW + timedelta(seconds=1), error_category="invalid_request"
    )

    assert failed_job.status is JobStatus.FAILED
    assert failed_job.completed_at == NOW + timedelta(seconds=1)
    assert finished_attempt.outcome is AttemptOutcome.PERMANENT_FAILURE
    with pytest.raises(JobTransitionError, match="only pending or retry-scheduled"):
        claim(failed_job)


def test_success_requires_current_attempt_and_no_pending_cancellation() -> None:
    running, attempt = claim(make_job())
    succeeded, finished_attempt = running.complete_success(attempt, NOW + timedelta(seconds=1))
    assert succeeded.status is JobStatus.SUCCEEDED
    assert finished_attempt.outcome is AttemptOutcome.SUCCEEDED

    cancelled_request = running.request_cancellation(NOW + timedelta(seconds=1))
    with pytest.raises(JobTransitionError, match="pending cancellation"):
        cancelled_request.complete_success(attempt, NOW + timedelta(seconds=2))
    with pytest.raises(JobTransitionError, match="does not own"):
        running.complete_success(replace(attempt, lease_token=uuid4()), NOW + timedelta(seconds=1))


def test_queued_cancellation_is_immediate_and_running_cancellation_needs_ack() -> None:
    queued = make_job().request_cancellation(NOW)
    assert queued.status is JobStatus.CANCELLED
    assert queued.completed_at == NOW

    running, attempt = claim(make_job())
    requested = running.request_cancellation(NOW + timedelta(seconds=1))
    assert requested.status is JobStatus.RUNNING
    assert requested.cancel_requested_at == NOW + timedelta(seconds=1)

    cancelled, finished_attempt = requested.acknowledge_cancellation(
        attempt, NOW + timedelta(seconds=2)
    )
    assert cancelled.status is JobStatus.CANCELLED
    assert cancelled.completed_at == NOW + timedelta(seconds=2)
    assert finished_attempt.outcome is AttemptOutcome.CANCELLED


def test_cancellation_acknowledgement_requires_request_and_current_attempt() -> None:
    running, attempt = claim(make_job())
    with pytest.raises(JobTransitionError, match="has not been requested"):
        running.acknowledge_cancellation(attempt, NOW + timedelta(seconds=1))
    requested = running.request_cancellation(NOW + timedelta(seconds=1))
    with pytest.raises(JobTransitionError, match="does not belong"):
        requested.acknowledge_cancellation(
            JobAttempt(
                job_id=uuid4(),
                attempt_number=attempt.attempt_number,
                worker_id=attempt.worker_id,
                lease_token=attempt.lease_token,
                started_at=attempt.started_at,
            ),
            NOW + timedelta(seconds=2),
        )


def test_cancellation_acknowledgement_cannot_precede_request() -> None:
    running, attempt = claim(make_job())
    requested = running.request_cancellation(NOW + timedelta(seconds=10))

    with pytest.raises(JobTransitionError, match="cannot precede cancel_requested_at"):
        requested.acknowledge_cancellation(attempt, NOW + timedelta(seconds=9))


def test_uncertain_failure_with_cancellation_requires_reconciliation() -> None:
    running, attempt = claim(make_job())
    requested = running.request_cancellation(NOW + timedelta(seconds=1))

    failed, ended_attempt = requested.fail_with_reconciliation(
        attempt, NOW + timedelta(seconds=2), error_category="transient"
    )

    assert failed.status is JobStatus.FAILED
    assert failed.recovery_disposition is RecoveryDisposition.RECONCILE
    assert failed.completed_at == NOW + timedelta(seconds=2)
    assert ended_attempt.id == attempt.id
    assert ended_attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
    assert ended_attempt.retry_decision == "reconcile_after_cancellation"


def test_uncertain_failure_transition_requires_cancellation_request() -> None:
    running, attempt = claim(make_job())

    with pytest.raises(JobTransitionError, match="requires a cancellation request"):
        running.fail_with_reconciliation(attempt, NOW + timedelta(seconds=1))


@pytest.mark.parametrize(
    (
        "disposition",
        "expected_status",
        "expected_recovery",
        "expected_outcome",
        "expected_decision",
    ),
    [
        (
            RecoveryDisposition.NONE,
            JobStatus.FAILED,
            RecoveryDisposition.RECONCILE,
            AttemptOutcome.RECONCILIATION_REQUIRED,
            "unclassified_reconcile",
        ),
        (
            RecoveryDisposition.RECONCILE,
            JobStatus.FAILED,
            RecoveryDisposition.RECONCILE,
            AttemptOutcome.RECONCILIATION_REQUIRED,
            "reconcile",
        ),
        (
            RecoveryDisposition.MANUAL_INTERVENTION,
            JobStatus.FAILED,
            RecoveryDisposition.MANUAL_INTERVENTION,
            AttemptOutcome.RECONCILIATION_REQUIRED,
            "manual_intervention",
        ),
    ],
)
def test_unknown_and_unsafe_expired_jobs_do_not_auto_retry(
    disposition: RecoveryDisposition,
    expected_status: JobStatus,
    expected_recovery: RecoveryDisposition,
    expected_outcome: AttemptOutcome,
    expected_decision: str,
) -> None:
    classified = make_job().classify_recovery(disposition)
    job, attempt = claim(classified)

    recovered, ended_attempt = job.recover_expired_lease(attempt, NOW + timedelta(seconds=60))

    assert recovered.status is expected_status
    assert recovered.recovery_disposition is expected_recovery
    assert ended_attempt.outcome is expected_outcome
    assert ended_attempt.retry_decision == expected_decision


def test_safe_recovery_retries_until_attempt_limit_then_fails() -> None:
    safe_job = make_job(max_attempts=2).classify_recovery(RecoveryDisposition.SAFE_RETRY)
    first_job, first_attempt = claim(safe_job)
    retry_at = NOW + timedelta(seconds=65)
    retry_job, expired_attempt = first_job.recover_expired_lease(
        first_attempt, NOW + timedelta(seconds=60), next_attempt_at=retry_at
    )

    assert retry_job.status is JobStatus.RETRY_SCHEDULED
    assert retry_job.recovery_disposition is RecoveryDisposition.SAFE_RETRY
    assert expired_attempt.outcome is AttemptOutcome.LEASE_EXPIRED
    assert expired_attempt.next_attempt_at == retry_at

    second_running, second_attempt = claim(retry_job, now=retry_at)
    exhausted, exhausted_attempt = second_running.recover_expired_lease(
        second_attempt, retry_at + timedelta(seconds=60)
    )
    assert exhausted.status is JobStatus.FAILED
    assert exhausted_attempt.outcome is AttemptOutcome.LEASE_EXPIRED
    assert exhausted_attempt.retry_decision == "exhausted"


def test_safe_retry_with_outstanding_cancellation_requires_reconciliation() -> None:
    safe_job = make_job(max_attempts=3).classify_recovery(RecoveryDisposition.SAFE_RETRY)
    running, attempt = claim(safe_job)
    cancellation_requested = running.request_cancellation(NOW + timedelta(seconds=10))

    recovered, ended_attempt = cancellation_requested.recover_expired_lease(
        attempt,
        NOW + timedelta(seconds=60),
        next_attempt_at=NOW + timedelta(seconds=65),
    )

    assert recovered.status is JobStatus.FAILED
    assert recovered.recovery_disposition is RecoveryDisposition.RECONCILE
    assert recovered.completed_at == NOW + timedelta(seconds=60)
    assert recovered.lease_token is None
    assert ended_attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED
    assert ended_attempt.retry_decision == "reconcile_after_cancellation"
    assert ended_attempt.next_attempt_at is None


def test_recovery_rejects_unexpired_lease() -> None:
    running, attempt = claim(make_job())
    with pytest.raises(JobTransitionError, match="lease has not expired"):
        running.recover_expired_lease(attempt, NOW + timedelta(seconds=59))


@pytest.mark.parametrize(
    ("initial_delay", "maximum_delay"),
    [
        (float("nan"), 10.0),
        (float("inf"), 10.0),
        (float("-inf"), 10.0),
        (5.0, float("nan")),
        (5.0, float("inf")),
        (5.0, float("-inf")),
    ],
)
def test_retry_policy_rejects_non_finite_delay_bounds(
    initial_delay: float, maximum_delay: float
) -> None:
    with pytest.raises(ValueError, match="finite and positive"):
        RetryPolicy(
            initial_delay_seconds=initial_delay,
            maximum_delay_seconds=maximum_delay,
        )


@pytest.mark.parametrize("random_value", [float("nan"), float("inf"), float("-inf")])
def test_retry_policy_rejects_non_finite_random_values(random_value: float) -> None:
    with pytest.raises(ValueError, match="random source"):
        RetryPolicy(random_source=lambda: random_value).delay_for_attempt(1)


def test_retry_policy_cannot_exceed_300_second_cap() -> None:
    with pytest.raises(ValueError, match="cannot exceed 300 seconds"):
        RetryPolicy(maximum_delay_seconds=301.0)


def test_retry_policy_bounds_work_for_very_large_attempt_numbers() -> None:
    policy = RetryPolicy(random_source=lambda: 0.0)

    assert policy.delay_for_attempt(10**100) == timedelta(seconds=150)


@pytest.mark.parametrize("attempt_number", [True, 1.5])
def test_retry_policy_rejects_non_integer_attempt_numbers(attempt_number: int | float) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        RetryPolicy().delay_for_attempt(cast(int, attempt_number))
