from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Condition, Event
from uuid import UUID, uuid4

import pytest

import techpulse.application.worker as worker_module
from techpulse.application.job_lifecycle import JobExecution
from techpulse.application.worker import (
    JobHandler,
    JobHandlerContext,
    PermanentJobError,
    RetryableJobError,
    WorkerCycleOutcome,
    WorkerRunner,
)
from techpulse.domain.jobs import BackgroundJob, JobTransitionError

NOW = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)


def make_execution(worker_id: str = "worker-test") -> JobExecution:
    job = BackgroundJob(
        job_type="test.handler",
        payload={"headline": "safe test payload"},
        created_at=NOW,
        scheduled_at=NOW,
        next_available_at=NOW,
    )
    claimed, attempt = job.claim(
        worker_id=worker_id,
        lease_token=uuid4(),
        now=NOW,
        lease_expires_at=NOW + timedelta(seconds=60),
    )
    return JobExecution(claimed, attempt)


class FakeClaim:
    def __init__(self, execution: JobExecution | None) -> None:
        self.execution = execution
        self.calls: list[str] = []

    def __call__(self, worker_id: str) -> JobExecution | None:
        self.calls.append(worker_id)
        return self.execution


class FakeRenew:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.calls: list[tuple[UUID, str, UUID]] = []
        self.called = Event()

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> bool:
        self.calls.append((job_id, worker_id, lease_token))
        self.called.set()
        return self.result


class FakeComplete:
    def __init__(self, result: JobExecution) -> None:
        self.result = result
        self.calls: list[tuple[UUID, str, UUID]] = []

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution:
        self.calls.append((job_id, worker_id, lease_token))
        return self.result


class FakeAcknowledgeCancellation:
    def __init__(self, result: JobExecution, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[UUID, str, UUID]] = []

    def __call__(self, job_id: UUID, worker_id: str, lease_token: UUID) -> JobExecution:
        self.calls.append((job_id, worker_id, lease_token))
        if self.error is not None:
            raise self.error
        return self.result


class FakeFailure:
    def __init__(self, result: JobExecution) -> None:
        self.result = result
        self.calls: list[tuple[UUID, str, UUID, str | None, str | None]] = []

    def __call__(
        self,
        job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        *,
        error_category: str | None = None,
        error_message: str | None = None,
    ) -> JobExecution:
        self.calls.append((job_id, worker_id, lease_token, error_category, error_message))
        return self.result


class CapturedLogger:
    def __init__(self) -> None:
        self.entries: list[tuple[str, dict[str, object] | None]] = []

    def info(self, message: str, *, extra: dict[str, object] | None = None) -> None:
        self.entries.append((message, extra))

    def warning(self, message: str, *, extra: dict[str, object] | None = None) -> None:
        self.entries.append((message, extra))

    def error(self, message: str, *, extra: dict[str, object] | None = None) -> None:
        self.entries.append((message, extra))

    def debug(self, message: str, *, extra: dict[str, object] | None = None) -> None:
        self.entries.append((message, extra))


class ManualHeartbeatWaiter:
    """Condition-driven heartbeat ticks; no test depends on sleep timing."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._ticks = 0
        self._wait_calls = 0
        self.waiting = Event()

    def __call__(self, stop: Event, timeout: float) -> bool:
        del timeout
        self.waiting.set()
        with self._condition:
            self._wait_calls += 1
            if self._wait_calls > 1 and self._ticks == 0:
                return True
            self._condition.wait_for(lambda: self._ticks > 0 or stop.is_set(), timeout=3)
            if stop.is_set():
                return True
            if self._ticks == 0:
                raise AssertionError("test failed to send heartbeat tick")
            self._ticks -= 1
            return False

    def tick(self) -> None:
        with self._condition:
            self._ticks += 1
            self._condition.notify_all()


def make_failure_result(execution: JobExecution, *, permanent: bool) -> JobExecution:
    if permanent:
        job, attempt = execution.job.fail_permanently(execution.attempt, NOW + timedelta(seconds=1))
    else:
        job, attempt = execution.job.fail_retryably(
            execution.attempt,
            NOW + timedelta(seconds=1),
            next_attempt_at=NOW + timedelta(seconds=4),
        )
    return JobExecution(job, attempt)


def make_runner(
    execution: JobExecution | None,
    *,
    handlers: Mapping[str, JobHandler] | None = None,
    renew: FakeRenew | None = None,
    complete: FakeComplete | None = None,
    permanent: FakeFailure | None = None,
    retryable: FakeFailure | None = None,
    acknowledge: FakeAcknowledgeCancellation | None = None,
    waiter: Callable[[Event, float], bool] | None = None,
    worker_id: str = "worker-test",
) -> tuple[WorkerRunner, FakeClaim, FakeRenew, FakeComplete, FakeFailure, FakeFailure]:
    actual_execution = execution or make_execution(worker_id)
    claim = FakeClaim(execution)
    renew_case = renew or FakeRenew()
    complete_case = complete or FakeComplete(actual_execution)
    acknowledge_case = acknowledge or FakeAcknowledgeCancellation(
        actual_execution, JobTransitionError("no cancellation requested")
    )
    permanent_case = permanent or FakeFailure(make_failure_result(actual_execution, permanent=True))
    retry_case = retryable or FakeFailure(make_failure_result(actual_execution, permanent=False))
    runner = WorkerRunner(
        worker_id=worker_id,
        handlers=handlers or {"test.handler": lambda _execution, _context: None},
        claim_job=claim,
        renew_job_lease=renew_case,
        acknowledge_cancellation=acknowledge_case,
        complete_job=complete_case,
        record_permanent_failure=permanent_case,
        record_retryable_failure=retry_case,
        poll_seconds=0.1,
        lease_renewal_seconds=0.1,
        shutdown_timeout_seconds=1,
        waiter=waiter or (lambda event, timeout: event.wait(timeout)),
    )
    return runner, claim, renew_case, complete_case, permanent_case, retry_case


def test_handler_dispatch_and_success_completion_use_claimed_ownership() -> None:
    execution = make_execution()
    seen: list[JobExecution] = []

    def handler(claimed: JobExecution, _context: JobHandlerContext) -> None:
        seen.append(claimed)

    runner, claim, _, complete, _, _ = make_runner(execution, handlers={"test.handler": handler})

    result = runner.run_once()

    assert result is WorkerCycleOutcome.SUCCEEDED
    assert seen == [execution]
    assert claim.calls == ["worker-test"]
    assert complete.calls == [(execution.job.id, "worker-test", execution.job.lease_token)]


def test_permanent_handler_error_uses_permanent_failure_use_case() -> None:
    execution = make_execution()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        raise PermanentJobError("sensitive details are not persisted")

    failure = FakeFailure(make_failure_result(execution, permanent=True))
    runner, _, _, complete, permanent, _ = make_runner(
        execution, handlers={"test.handler": handler}, permanent=failure
    )

    assert runner.run_once() is WorkerCycleOutcome.PERMANENT_FAILURE
    assert permanent.calls[0][3:] == (
        "handler_permanent_failure",
        "Handler reported a permanent failure.",
    )
    assert complete.calls == []


def test_retryable_handler_error_uses_retry_failure_use_case() -> None:
    execution = make_execution()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        raise RetryableJobError("temporary failure")

    failure = FakeFailure(make_failure_result(execution, permanent=False))
    runner, _, _, complete, _, retry = make_runner(
        execution, handlers={"test.handler": handler}, retryable=failure
    )

    assert runner.run_once() is WorkerCycleOutcome.RETRYABLE_FAILURE
    assert retry.calls[0][3] == "handler_retryable_failure"
    assert complete.calls == []


def test_unexpected_handler_exception_is_recorded_retryably_without_logging_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = CapturedLogger()
    monkeypatch.setattr(worker_module, "logger", logger)
    execution = make_execution()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        raise RuntimeError("password=secret-value")

    failure = FakeFailure(make_failure_result(execution, permanent=False))
    runner, _, _, _, _, retry = make_runner(
        execution, handlers={"test.handler": handler}, retryable=failure
    )
    assert runner.run_once() is WorkerCycleOutcome.RETRYABLE_FAILURE
    assert retry.calls[0][3:] == (
        "unexpected_handler_error",
        "Handler raised an unexpected exception.",
    )
    log_text = repr(logger.entries)
    assert "secret-value" not in log_text
    assert "job handler raised an unexpected exception" in log_text
    assert "RuntimeError" in log_text


def test_polling_without_available_jobs_does_not_run_handler() -> None:
    handler_calls: list[bool] = []
    runner, claim, _, complete, _, _ = make_runner(
        None,
        handlers={"test.handler": lambda _execution, _context: handler_calls.append(True)},
    )

    assert runner.run_once() is WorkerCycleOutcome.NO_JOB
    assert claim.calls == ["worker-test"]
    assert handler_calls == []
    assert complete.calls == []


def test_lease_renewal_runs_during_handler_and_stops_before_completion() -> None:
    execution = make_execution()
    waiter = ManualHeartbeatWaiter()
    handler_started = Event()
    renewal = FakeRenew()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        handler_started.set()
        assert renewal.called.wait(timeout=3)

    runner, _, _, complete, _, _ = make_runner(
        execution,
        handlers={"test.handler": handler},
        renew=renewal,
        waiter=waiter,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner.run_once)
        assert handler_started.wait(timeout=3)
        assert waiter.waiting.wait(timeout=3)
        waiter.tick()
        assert future.result(timeout=3) is WorkerCycleOutcome.SUCCEEDED

    assert len(renewal.calls) == 1
    assert len(complete.calls) == 1


def test_lease_renewal_failure_signals_handler_and_skips_completion() -> None:
    execution = make_execution()
    waiter = ManualHeartbeatWaiter()
    handler_started = Event()
    renewal = FakeRenew(result=False)
    contexts: list[JobHandlerContext] = []

    def handler(_execution: JobExecution, context: JobHandlerContext) -> None:
        contexts.append(context)
        handler_started.set()
        assert context.stop_requested.wait(timeout=3)

    runner, _, _, complete, _, _ = make_runner(
        execution,
        handlers={"test.handler": handler},
        renew=renewal,
        waiter=waiter,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner.run_once)
        assert handler_started.wait(timeout=3)
        assert waiter.waiting.wait(timeout=3)
        waiter.tick()
        assert future.result(timeout=3) is WorkerCycleOutcome.LOST_LEASE

    assert len(renewal.calls) == 1
    assert contexts[0].lease_lost.is_set()
    assert complete.calls == []


def test_renewal_rejection_acknowledges_cooperative_cancellation() -> None:
    execution = make_execution()
    waiter = ManualHeartbeatWaiter()
    handler_started = Event()
    renewal = FakeRenew(result=False)
    acknowledgement = FakeAcknowledgeCancellation(execution)

    def handler(_execution: JobExecution, context: JobHandlerContext) -> None:
        handler_started.set()
        assert context.stop_requested.wait(timeout=3)

    runner, _, _, complete, _, _ = make_runner(
        execution,
        handlers={"test.handler": handler},
        renew=renewal,
        acknowledge=acknowledgement,
        waiter=waiter,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner.run_once)
        assert handler_started.wait(timeout=3)
        assert waiter.waiting.wait(timeout=3)
        waiter.tick()
        assert future.result(timeout=3) is WorkerCycleOutcome.CANCELLED

    assert acknowledgement.calls == [(execution.job.id, "worker-test", execution.job.lease_token)]
    assert complete.calls == []


def test_graceful_shutdown_stops_polling_for_new_jobs() -> None:
    def wake_and_stop(event: Event, _timeout: float) -> bool:
        event.set()
        return True

    runner, claim, _, _, _, _ = make_runner(None, waiter=wake_and_stop)
    runner.run_forever()
    assert claim.calls == ["worker-test"]
    assert runner.run_once() is WorkerCycleOutcome.NO_JOB
    assert claim.calls == ["worker-test"]


def test_shutdown_signals_active_handler_and_does_not_claim_again() -> None:
    execution = make_execution()
    handler_started = Event()
    context_received: list[JobHandlerContext] = []

    def handler(_execution: JobExecution, context: JobHandlerContext) -> None:
        context_received.append(context)
        handler_started.set()
        assert context.stop_requested.wait(timeout=3)

    runner, claim, _, complete, _, _ = make_runner(execution, handlers={"test.handler": handler})
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner.run_once)
        assert handler_started.wait(timeout=3)
        runner.request_shutdown()
        assert future.result(timeout=3) is WorkerCycleOutcome.SUCCEEDED

    assert context_received[0].stop_requested.is_set()
    assert complete.calls
    assert runner.run_once() is WorkerCycleOutcome.NO_JOB
    assert claim.calls == ["worker-test"]


def test_keyboard_interrupt_cleans_up_without_persisting_a_handler_result() -> None:
    execution = make_execution()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        raise KeyboardInterrupt

    runner, _, _, complete, permanent, retry = make_runner(
        execution, handlers={"test.handler": handler}
    )
    with pytest.raises(KeyboardInterrupt):
        runner.run_once()
    assert complete.calls == []
    assert permanent.calls == []
    assert retry.calls == []


def test_multiple_workers_keep_claim_identity_and_handler_execution_independent() -> None:
    executions = [make_execution("worker-a"), make_execution("worker-b")]
    seen: list[str] = []
    complete = FakeComplete(executions[0])
    runners = [
        make_runner(
            execution,
            worker_id=worker_id,
            handlers={"test.handler": lambda item, _context: seen.append(item.job.worker_id or "")},
            complete=complete,
        )[0]
        for worker_id, execution in zip(("worker-a", "worker-b"), executions, strict=True)
    ]

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda runner: runner.run_once(), runners))

    assert outcomes == [WorkerCycleOutcome.SUCCEEDED, WorkerCycleOutcome.SUCCEEDED]
    assert sorted(seen) == ["worker-a", "worker-b"]
    assert {call[1] for call in complete.calls} == {"worker-a", "worker-b"}


def test_one_worker_does_not_accept_overlapping_local_cycles() -> None:
    execution = make_execution()
    handler_started = Event()
    finish_handler = Event()

    def handler(_execution: JobExecution, _context: JobHandlerContext) -> None:
        handler_started.set()
        assert finish_handler.wait(timeout=3)

    runner, claim, _, _, _, _ = make_runner(execution, handlers={"test.handler": handler})
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(runner.run_once)
        assert handler_started.wait(timeout=3)
        assert runner.run_once() is WorkerCycleOutcome.NO_JOB
        finish_handler.set()
        assert first.result(timeout=3) is WorkerCycleOutcome.SUCCEEDED

    assert claim.calls == ["worker-test"]
