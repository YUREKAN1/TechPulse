"""Persistence-independent job domain types."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from techpulse.domain.job_payloads import JobPayload, validate_job_payload


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    RETRY_SCHEDULED = "retry_scheduled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RecoveryDisposition(StrEnum):
    NONE = "none"
    SAFE_RETRY = "safe_retry"
    RECONCILE = "reconcile"
    MANUAL_INTERVENTION = "manual_intervention"


class AttemptOutcome(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    RETRYABLE_FAILURE = "retryable_failure"
    PERMANENT_FAILURE = "permanent_failure"
    LEASE_EXPIRED = "lease_expired"
    CANCELLED = "cancelled"
    RECONCILIATION_REQUIRED = "reconciliation_required"


class JobTransitionError(ValueError):
    """Raised when a job or attempt cannot make the requested transition."""


def _utc_datetime(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise JobTransitionError(f"{name} must include a timezone")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class JobAttempt:
    job_id: UUID
    attempt_number: int
    worker_id: str | None
    lease_token: UUID | None
    started_at: datetime
    id: UUID = field(default_factory=uuid4)
    ended_at: datetime | None = None
    outcome: AttemptOutcome = AttemptOutcome.RUNNING
    error_category: str | None = None
    error_message: str | None = None
    retry_decision: str | None = None
    next_attempt_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.attempt_number < 1:
            raise ValueError("attempt_number must be positive")

    def finish(
        self,
        outcome: AttemptOutcome,
        ended_at: datetime,
        *,
        retry_decision: str | None = None,
        next_attempt_at: datetime | None = None,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> JobAttempt:
        """Return a finished attempt; running attempts cannot be finished twice."""
        if self.outcome is not AttemptOutcome.RUNNING or self.ended_at is not None:
            raise JobTransitionError("only a running attempt can be finished")
        finished = _utc_datetime(ended_at, "ended_at")
        started = _utc_datetime(self.started_at, "started_at")
        if finished < started:
            raise JobTransitionError("ended_at cannot precede started_at")
        if outcome is AttemptOutcome.RUNNING:
            raise JobTransitionError("a finished attempt cannot have running outcome")
        next_attempt = (
            _utc_datetime(next_attempt_at, "next_attempt_at")
            if next_attempt_at is not None
            else None
        )
        if next_attempt is not None:
            if outcome not in {
                AttemptOutcome.RETRYABLE_FAILURE,
                AttemptOutcome.LEASE_EXPIRED,
            }:
                raise JobTransitionError("only retryable outcomes can have next_attempt_at")
            if next_attempt < finished:
                raise JobTransitionError("next_attempt_at cannot precede ended_at")
        return replace(
            self,
            ended_at=finished,
            outcome=outcome,
            retry_decision=retry_decision,
            next_attempt_at=next_attempt,
            error_category=error_category,
            error_message=error_message,
        )


@dataclass(frozen=True, slots=True)
class BackgroundJob:
    job_type: str
    payload: JobPayload
    created_at: datetime
    scheduled_at: datetime
    next_available_at: datetime
    id: UUID = field(default_factory=uuid4)
    status: JobStatus = JobStatus.PENDING
    completed_at: datetime | None = None
    attempt_count: int = 0
    max_attempts: int = 5
    worker_id: str | None = None
    lease_token: UUID | None = None
    lease_expires_at: datetime | None = None
    cancel_requested_at: datetime | None = None
    recovery_disposition: RecoveryDisposition = RecoveryDisposition.NONE
    error_category: str | None = None
    error_message: str | None = None
    idempotency_key: str | None = None
    request_fingerprint: str | None = None
    correlation_id: UUID | None = None

    def __post_init__(self) -> None:
        if not self.job_type.strip():
            raise ValueError("job_type must not be empty")
        if len(self.job_type) > 120:
            raise ValueError("job_type must be at most 120 characters")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if not 0 <= self.attempt_count <= self.max_attempts:
            raise ValueError("attempt_count must be between zero and max_attempts")
        if self.idempotency_key is not None and not self.idempotency_key.strip():
            raise ValueError("idempotency_key must not be empty")
        if self.idempotency_key is not None and len(self.idempotency_key) > 255:
            raise ValueError("idempotency_key must be at most 255 characters")
        object.__setattr__(self, "payload", validate_job_payload(self.payload))

    def claim(
        self,
        *,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_expires_at: datetime,
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Return the running job and its new attempt after a valid claim."""
        current_time = _utc_datetime(now, "now")
        expires = _utc_datetime(lease_expires_at, "lease_expires_at")
        if self.status not in {JobStatus.PENDING, JobStatus.RETRY_SCHEDULED}:
            raise JobTransitionError("only pending or retry-scheduled jobs can be claimed")
        if _utc_datetime(self.next_available_at, "next_available_at") > current_time:
            raise JobTransitionError("job is not available yet")
        if self.attempt_count >= self.max_attempts:
            raise JobTransitionError("job has exhausted its maximum attempts")
        if not worker_id.strip():
            raise JobTransitionError("worker_id must not be empty")
        if expires <= current_time:
            raise JobTransitionError("lease expiry must be later than claim time")

        attempt_number = self.attempt_count + 1
        attempt = JobAttempt(
            job_id=self.id,
            attempt_number=attempt_number,
            worker_id=worker_id,
            lease_token=lease_token,
            started_at=current_time,
        )
        claimed = replace(
            self,
            status=JobStatus.RUNNING,
            attempt_count=attempt_number,
            worker_id=worker_id,
            lease_token=lease_token,
            lease_expires_at=expires,
        )
        return claimed, attempt

    def classify_recovery(self, disposition: RecoveryDisposition) -> BackgroundJob:
        """Set an explicit recovery classification before execution begins."""
        if self.status not in {JobStatus.PENDING, JobStatus.RETRY_SCHEDULED}:
            raise JobTransitionError("recovery policy can only be set before a claim")
        return replace(self, recovery_disposition=disposition)

    def complete_success(
        self, attempt: JobAttempt, completed_at: datetime
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Complete the current attempt unless cancellation is still requested."""
        self._require_current_attempt(attempt)
        if self.cancel_requested_at is not None:
            raise JobTransitionError("successful completion is blocked by pending cancellation")
        completed = _utc_datetime(completed_at, "completed_at")
        finished_attempt = attempt.finish(AttemptOutcome.SUCCEEDED, completed)
        return self._without_lease(
            status=JobStatus.SUCCEEDED, completed_at=completed
        ), finished_attempt

    def fail_permanently(
        self,
        attempt: JobAttempt,
        failed_at: datetime,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Record a permanent failure as a terminal job outcome."""
        self._require_current_attempt(attempt)
        failed = _utc_datetime(failed_at, "failed_at")
        finished_attempt = attempt.finish(
            AttemptOutcome.PERMANENT_FAILURE,
            failed,
            retry_decision="permanent",
            error_category=error_category,
            error_message=error_message,
        )
        job = replace(
            self._without_lease(status=JobStatus.FAILED, completed_at=failed),
            error_category=error_category,
            error_message=error_message,
        )
        return job, finished_attempt

    def fail_with_reconciliation(
        self,
        attempt: JobAttempt,
        failed_at: datetime,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Record an uncertain failure when cancellation was not acknowledged."""
        self._require_current_attempt(attempt)
        if self.cancel_requested_at is None:
            raise JobTransitionError("reconciliation failure requires a cancellation request")
        failed = _utc_datetime(failed_at, "failed_at")
        finished_attempt = attempt.finish(
            AttemptOutcome.RECONCILIATION_REQUIRED,
            failed,
            retry_decision="reconcile_after_cancellation",
            error_category=error_category,
            error_message=error_message,
        )
        job = self._without_lease(status=JobStatus.FAILED, completed_at=failed)
        return (
            replace(
                job,
                recovery_disposition=RecoveryDisposition.RECONCILE,
                error_category=error_category,
                error_message=error_message,
            ),
            finished_attempt,
        )

    def fail_retryably(
        self,
        attempt: JobAttempt,
        failed_at: datetime,
        *,
        next_attempt_at: datetime | None,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Schedule a transient failure or finish the job when attempts are exhausted."""
        self._require_current_attempt(attempt)
        failed = _utc_datetime(failed_at, "failed_at")
        exhausted = self.attempt_count >= self.max_attempts
        available = (
            _utc_datetime(next_attempt_at, "next_attempt_at")
            if next_attempt_at is not None
            else None
        )
        if exhausted and available is not None:
            raise JobTransitionError("exhausted jobs cannot schedule another attempt")
        if not exhausted and available is None:
            raise JobTransitionError("retryable failure requires next_attempt_at")
        if available is not None and available < failed:
            raise JobTransitionError("next_attempt_at cannot precede failed_at")
        finished_attempt = attempt.finish(
            AttemptOutcome.RETRYABLE_FAILURE,
            failed,
            retry_decision="exhausted" if exhausted else "scheduled",
            next_attempt_at=None if exhausted else available,
            error_category=error_category,
            error_message=error_message,
        )
        if exhausted:
            job = self._without_lease(status=JobStatus.FAILED, completed_at=failed)
        else:
            job = self._without_lease(
                status=JobStatus.RETRY_SCHEDULED,
                # A timestamp is guaranteed above for non-exhausted jobs.
                next_available_at=available,
            )
        job = replace(job, error_category=error_category, error_message=error_message)
        return job, finished_attempt

    def request_cancellation(self, requested_at: datetime) -> BackgroundJob:
        """Cancel queued work immediately or request cooperative running cancellation."""
        requested = _utc_datetime(requested_at, "requested_at")
        if self.status in {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}:
            raise JobTransitionError("terminal jobs cannot be cancelled")
        if self.cancel_requested_at is not None:
            return self
        if self.status in {JobStatus.PENDING, JobStatus.RETRY_SCHEDULED}:
            return replace(
                self._without_lease(status=JobStatus.CANCELLED, completed_at=requested),
                cancel_requested_at=requested,
            )
        return replace(self, cancel_requested_at=requested)

    def acknowledge_cancellation(
        self, attempt: JobAttempt, acknowledged_at: datetime
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Finish a running job as cancelled after its owner reaches a safe point."""
        self._require_current_attempt(attempt)
        if self.cancel_requested_at is None:
            raise JobTransitionError("cancellation has not been requested")
        acknowledged = _utc_datetime(acknowledged_at, "acknowledged_at")
        requested = _utc_datetime(self.cancel_requested_at, "cancel_requested_at")
        if acknowledged < requested:
            raise JobTransitionError("acknowledged_at cannot precede cancel_requested_at")
        finished_attempt = attempt.finish(AttemptOutcome.CANCELLED, acknowledged)
        cancelled = self._without_lease(
            status=JobStatus.CANCELLED,
            completed_at=acknowledged,
        )
        return cancelled, finished_attempt

    def recover_expired_lease(
        self,
        attempt: JobAttempt,
        recovered_at: datetime,
        *,
        next_attempt_at: datetime | None = None,
    ) -> tuple[BackgroundJob, JobAttempt]:
        """Apply domain recovery policy to an expired lease without persistence."""
        self._require_current_attempt(attempt)
        recovered = _utc_datetime(recovered_at, "recovered_at")
        if self.lease_expires_at is None:
            raise JobTransitionError("running job has no lease expiry")
        if _utc_datetime(self.lease_expires_at, "lease_expires_at") > recovered:
            raise JobTransitionError("lease has not expired")

        if self.cancel_requested_at is not None:
            ended_attempt = attempt.finish(
                AttemptOutcome.RECONCILIATION_REQUIRED,
                recovered,
                retry_decision="reconcile_after_cancellation",
            )
            terminal = self._without_lease(status=JobStatus.FAILED, completed_at=recovered)
            return (
                replace(terminal, recovery_disposition=RecoveryDisposition.RECONCILE),
                ended_attempt,
            )

        if self.recovery_disposition is RecoveryDisposition.SAFE_RETRY:
            if self.attempt_count < self.max_attempts:
                if next_attempt_at is None:
                    raise JobTransitionError("safe retry requires next_attempt_at")
                available = _utc_datetime(next_attempt_at, "next_attempt_at")
                if available < recovered:
                    raise JobTransitionError("next_attempt_at cannot precede recovery time")
                ended_attempt = attempt.finish(
                    AttemptOutcome.LEASE_EXPIRED,
                    recovered,
                    retry_decision="safe_retry_scheduled",
                    next_attempt_at=available,
                )
                return (
                    self._without_lease(
                        status=JobStatus.RETRY_SCHEDULED,
                        next_available_at=available,
                    ),
                    ended_attempt,
                )
            ended_attempt = attempt.finish(
                AttemptOutcome.LEASE_EXPIRED,
                recovered,
                retry_decision="exhausted",
            )
            return (
                self._without_lease(status=JobStatus.FAILED, completed_at=recovered),
                ended_attempt,
            )

        disposition = self.recovery_disposition
        retry_decision = disposition.value
        if disposition is RecoveryDisposition.NONE:
            disposition = RecoveryDisposition.RECONCILE
            retry_decision = "unclassified_reconcile"
        ended_attempt = attempt.finish(
            AttemptOutcome.RECONCILIATION_REQUIRED,
            recovered,
            retry_decision=retry_decision,
        )
        terminal = self._without_lease(status=JobStatus.FAILED, completed_at=recovered)
        return replace(terminal, recovery_disposition=disposition), ended_attempt

    def _require_current_attempt(self, attempt: JobAttempt) -> None:
        if self.status is not JobStatus.RUNNING:
            raise JobTransitionError("job is not running")
        if attempt.job_id != self.id or attempt.attempt_number != self.attempt_count:
            raise JobTransitionError("attempt does not belong to the current job execution")
        if attempt.outcome is not AttemptOutcome.RUNNING or attempt.ended_at is not None:
            raise JobTransitionError("attempt is not running")
        if attempt.worker_id != self.worker_id or attempt.lease_token != self.lease_token:
            raise JobTransitionError("attempt does not own the current job lease")

    def _without_lease(
        self,
        *,
        status: JobStatus,
        completed_at: datetime | None = None,
        next_available_at: datetime | None = None,
    ) -> BackgroundJob:
        return replace(
            self,
            status=status,
            completed_at=completed_at,
            next_available_at=next_available_at or self.next_available_at,
            worker_id=None,
            lease_token=None,
            lease_expires_at=None,
        )
