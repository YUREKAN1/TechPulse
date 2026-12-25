"""Independent synchronous job worker with a lease heartbeat thread."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from enum import StrEnum
from math import isfinite
from threading import Event, Lock, Thread
from typing import Protocol, TypeAlias
from uuid import UUID

from techpulse.application.job_lifecycle import JobExecution, StaleLeaseError
from techpulse.domain.jobs import AttemptOutcome, JobTransitionError

logger = logging.getLogger(__name__)


class PermanentJobError(Exception):
    """A handler-reported permanent failure; exception text is never persisted."""


class RetryableJobError(Exception):
    """A handler-reported transient failure; exception text is never persisted."""


class WorkerCycleOutcome(StrEnum):
    NO_JOB = "no_job"
    SUCCEEDED = "succeeded"
    PERMANENT_FAILURE = "permanent_failure"
    RETRYABLE_FAILURE = "retryable_failure"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    LOST_LEASE = "lost_lease"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"


class JobHandlerContext:
    """Cooperative stop signals provided to a synchronous handler."""

    def __init__(self, stop_requested: Event, lease_lost: Event) -> None:
        self._stop_requested = stop_requested
        self._lease_lost = lease_lost

    @property
    def stop_requested(self) -> Event:
        """Set when shutdown or lease loss asks the handler to stop safely."""
        return self._stop_requested

    @property
    def lease_lost(self) -> Event:
        """Set when the renewal operation rejects or cannot verify ownership."""
        return self._lease_lost


JobHandler: TypeAlias = Callable[[JobExecution, JobHandlerContext], None]
"""Typed handler contract; handler work runs outside database transactions."""


class ClaimUseCase(Protocol):
    def __call__(self, worker_id: str) -> JobExecution | None: ...


class RenewUseCase(Protocol):
    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> bool: ...


class CompleteUseCase(Protocol):
    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution: ...


class AcknowledgeCancellationUseCase(Protocol):
    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution: ...


class FailureUseCase(Protocol):
    def __call__(
        self,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> JobExecution: ...


WaitFunction = Callable[[Event, float], bool]


def _event_wait(event: Event, timeout: float) -> bool:
    return event.wait(timeout)


class WorkerRunner:
    """Claim, dispatch, heartbeat, and persist one job at a time per worker."""

    def __init__(
        self,
        *,
        worker_id: str,
        handlers: Mapping[str, JobHandler],
        claim_job: ClaimUseCase,
        renew_job_lease: RenewUseCase,
        acknowledge_cancellation: AcknowledgeCancellationUseCase,
        complete_job: CompleteUseCase,
        record_permanent_failure: FailureUseCase,
        record_retryable_failure: FailureUseCase,
        poll_seconds: float = 2.0,
        lease_renewal_seconds: float = 20.0,
        shutdown_timeout_seconds: float = 30.0,
        waiter: WaitFunction = _event_wait,
    ) -> None:
        if not worker_id.strip() or len(worker_id) > 200:
            raise ValueError("worker_id must contain 1 to 200 characters")
        if not all(
            isfinite(value) and value > 0
            for value in (poll_seconds, lease_renewal_seconds, shutdown_timeout_seconds)
        ):
            raise ValueError("worker intervals must be finite and positive")
        if not handlers:
            raise ValueError("at least one job handler must be registered")
        if any(
            not job_type.strip() or not callable(handler) for job_type, handler in handlers.items()
        ):
            raise ValueError("job handler registrations must have a job type and callable handler")

        self._worker_id = worker_id.strip()
        self._handlers = dict(handlers)
        self._claim_job = claim_job
        self._renew_job_lease = renew_job_lease
        self._acknowledge_cancellation = acknowledge_cancellation
        self._complete_job = complete_job
        self._record_permanent_failure = record_permanent_failure
        self._record_retryable_failure = record_retryable_failure
        self._poll_seconds = poll_seconds
        self._lease_renewal_seconds = lease_renewal_seconds
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._waiter = waiter
        self._shutdown = Event()
        self._active_lock = Lock()
        self._cycle_lock = Lock()
        self._active_stop: Event | None = None

    def request_shutdown(self) -> None:
        """Stop claiming and signal the active handler to stop cooperatively."""
        self._shutdown.set()
        with self._active_lock:
            if self._active_stop is not None:
                self._active_stop.set()

    def run_forever(self) -> None:
        """Poll until shutdown; KeyboardInterrupt leaves unfinished work leased."""
        logger.info("worker started", extra={"worker_id": self._worker_id})
        try:
            while not self._shutdown.is_set():
                outcome = self.run_once()
                if outcome is WorkerCycleOutcome.NO_JOB and not self._shutdown.is_set():
                    self._waiter(self._shutdown, self._poll_seconds)
        except KeyboardInterrupt:
            self.request_shutdown()
            logger.info("worker interrupted; active work will be recovered by lease expiry")
        finally:
            self.request_shutdown()
            logger.info("worker stopped", extra={"worker_id": self._worker_id})

    def run_once(self) -> WorkerCycleOutcome:
        """Claim and execute at most one job, returning immediately when idle."""
        if not self._cycle_lock.acquire(blocking=False):
            return WorkerCycleOutcome.NO_JOB
        try:
            return self._run_cycle()
        finally:
            self._cycle_lock.release()

    def _run_cycle(self) -> WorkerCycleOutcome:
        if self._shutdown.is_set():
            return WorkerCycleOutcome.NO_JOB
        execution = self._claim_job(self._worker_id)
        if execution is None:
            return WorkerCycleOutcome.NO_JOB

        fields = self._log_fields(execution)
        logger.info("job claimed", extra=fields)
        token = execution.job.lease_token
        if token is None or execution.job.worker_id != self._worker_id:
            raise RuntimeError("claim use case returned a job without this worker's lease")
        if self._shutdown.is_set():
            logger.info("claimed job left for lease recovery during shutdown", extra=fields)
            return WorkerCycleOutcome.INTERRUPTED
        return self._execute(execution, token)

    def _execute(self, execution: JobExecution, lease_token: UUID) -> WorkerCycleOutcome:
        stop_heartbeat = Event()
        stop_handler = Event()
        lease_lost = Event()
        renewal_rejected = Event()
        with self._active_lock:
            self._active_stop = stop_handler
            if self._shutdown.is_set():
                stop_handler.set()

        heartbeat = Thread(
            target=self._heartbeat,
            args=(
                execution,
                lease_token,
                stop_heartbeat,
                stop_handler,
                lease_lost,
                renewal_rejected,
            ),
            name=f"techpulse-lease-{execution.job.id}",
            daemon=True,
        )
        heartbeat.start()
        handler = self._handlers.get(execution.job.job_type)
        handler_error: Exception | None = None
        try:
            if handler is not None:
                handler(execution, JobHandlerContext(stop_handler, lease_lost))
        except Exception as error:
            handler_error = error
        finally:
            # Stop and join before any terminal persistence operation begins.
            stop_handler.set()
            stop_heartbeat.set()
            heartbeat.join(timeout=self._shutdown_timeout_seconds)
            with self._active_lock:
                self._active_stop = None
            if heartbeat.is_alive():
                lease_lost.set()
                logger.error(
                    "lease heartbeat did not stop before timeout",
                    extra=self._log_fields(execution),
                )

        if lease_lost.is_set():
            if renewal_rejected.is_set():
                try:
                    self._acknowledge_cancellation(execution.job.id, self._worker_id, lease_token)
                except (JobTransitionError, StaleLeaseError):
                    return self._lost_lease(
                        execution, "renewal rejection was not an acknowledgeable cancellation"
                    )
                logger.info("job cancellation acknowledged", extra=self._log_fields(execution))
                return WorkerCycleOutcome.CANCELLED
            return self._lost_lease(execution, "handler ended after lease loss")
        if handler is None:
            return self._record_failure(
                self._record_permanent_failure,
                execution,
                lease_token,
                category="unregistered_job_type",
                message="No handler is registered for this job type.",
            )
        if isinstance(handler_error, PermanentJobError):
            return self._record_failure(
                self._record_permanent_failure,
                execution,
                lease_token,
                category="handler_permanent_failure",
                message="Handler reported a permanent failure.",
            )
        if isinstance(handler_error, RetryableJobError):
            return self._record_failure(
                self._record_retryable_failure,
                execution,
                lease_token,
                category="handler_retryable_failure",
                message="Handler reported a retryable failure.",
            )
        if handler_error is not None:
            logger.error(
                "job handler raised an unexpected exception; recording retryable failure",
                extra={
                    **self._log_fields(execution),
                    "exception_type": type(handler_error).__name__,
                },
            )
            return self._record_failure(
                self._record_retryable_failure,
                execution,
                lease_token,
                category="unexpected_handler_error",
                message="Handler raised an unexpected exception.",
            )

        try:
            self._complete_job(execution.job.id, self._worker_id, lease_token)
        except StaleLeaseError:
            return self._lost_lease(execution, "completion rejected by lease fence")
        logger.info("job completed", extra=self._log_fields(execution))
        return WorkerCycleOutcome.SUCCEEDED

    def _heartbeat(
        self,
        execution: JobExecution,
        lease_token: UUID,
        stop_heartbeat: Event,
        stop_handler: Event,
        lease_lost: Event,
        renewal_rejected: Event,
    ) -> None:
        while not self._waiter(stop_heartbeat, self._lease_renewal_seconds):
            try:
                renewed = self._renew_job_lease(execution.job.id, self._worker_id, lease_token)
            except Exception as error:
                lease_lost.set()
                stop_handler.set()
                logger.error(
                    "lease renewal failed; handler must stop and recovery will decide the outcome",
                    extra={**self._log_fields(execution), "exception_type": type(error).__name__},
                )
                return
            if not renewed:
                renewal_rejected.set()
                lease_lost.set()
                stop_handler.set()
                logger.warning("lease renewal rejected", extra=self._log_fields(execution))
                return
            logger.debug("lease renewed", extra=self._log_fields(execution))

    def _record_failure(
        self,
        use_case: FailureUseCase,
        execution: JobExecution,
        lease_token: UUID,
        *,
        category: str,
        message: str,
    ) -> WorkerCycleOutcome:
        try:
            result = use_case(
                execution.job.id,
                self._worker_id,
                lease_token,
                error_category=category,
                error_message=message,
            )
        except StaleLeaseError:
            return self._lost_lease(execution, "failure rejected by lease fence")
        if result.attempt.outcome is AttemptOutcome.RECONCILIATION_REQUIRED:
            logger.warning("job requires reconciliation", extra=self._log_fields(execution))
            return WorkerCycleOutcome.RECONCILIATION_REQUIRED
        if result.job.status.value == "retry_scheduled":
            logger.info("job retry scheduled", extra=self._log_fields(execution))
            return WorkerCycleOutcome.RETRYABLE_FAILURE
        if result.job.status.value == "failed":
            logger.warning(
                "job entered terminal failure or reconciliation", extra=self._log_fields(execution)
            )
        else:
            logger.info("job failure recorded", extra=self._log_fields(execution))
        return WorkerCycleOutcome.PERMANENT_FAILURE

    def _lost_lease(self, execution: JobExecution, reason: str) -> WorkerCycleOutcome:
        logger.warning(reason, extra=self._log_fields(execution))
        return WorkerCycleOutcome.LOST_LEASE

    def _log_fields(self, execution: JobExecution) -> dict[str, object]:
        return {
            "job_id": str(execution.job.id),
            "job_type": execution.job.job_type,
            "attempt_number": execution.attempt.attempt_number,
            "worker_id": self._worker_id,
            "correlation_id": (
                str(execution.job.correlation_id) if execution.job.correlation_id else None
            ),
        }
