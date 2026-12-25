"""Composition root for running workers independently from Streamlit."""

from __future__ import annotations

import os
import signal
import socket
from collections.abc import Mapping
from threading import current_thread, main_thread
from typing import cast

from techpulse.application.job_lifecycle import (
    AcknowledgeJobCancellation,
    ClaimJob,
    CompleteJobSuccessfully,
    JobLifecycleUnitOfWork,
    RecordPermanentFailure,
    RecordRetryableFailure,
    RenewJobLease,
)
from techpulse.application.worker import JobHandler, WorkerRunner
from techpulse.config import Settings
from techpulse.domain.job_retry import RetryPolicy
from techpulse.infrastructure.database.engine import create_database_engine
from techpulse.infrastructure.database.session import create_session_factory
from techpulse.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from techpulse.logging_config import configure_logging


def run_worker_process(
    handlers: Mapping[str, JobHandler],
    settings: Settings | None = None,
) -> None:
    """Run the worker application using the configured database and logging.

    Applications register job handlers and call this from their own process
    entry point. This function has no Streamlit dependency and creates no
    application tables; migrations remain an explicit operator action.
    """
    resolved_settings = settings or Settings()
    if not handlers:
        raise ValueError("at least one job handler must be registered")
    configure_logging(resolved_settings.log_level)
    engine = create_database_engine(resolved_settings)
    session_factory = create_session_factory(engine)

    def unit_of_work_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    def lifecycle_unit_of_work_factory() -> JobLifecycleUnitOfWork:
        return cast(JobLifecycleUnitOfWork, SqlAlchemyUnitOfWork(session_factory))

    retry_policy = RetryPolicy(
        initial_delay_seconds=resolved_settings.worker_initial_retry_seconds,
        maximum_delay_seconds=resolved_settings.worker_max_retry_seconds,
    )
    worker_id = resolved_settings.worker_id or f"{socket.gethostname()}-{os.getpid()}"
    previous_sigterm = None
    try:
        runner = WorkerRunner(
            worker_id=worker_id,
            handlers=handlers,
            claim_job=ClaimJob(
                unit_of_work_factory,
                lease_seconds=resolved_settings.worker_lease_seconds,
            ),
            renew_job_lease=RenewJobLease(
                unit_of_work_factory,
                lease_seconds=resolved_settings.worker_lease_seconds,
            ),
            acknowledge_cancellation=AcknowledgeJobCancellation(lifecycle_unit_of_work_factory),
            complete_job=CompleteJobSuccessfully(lifecycle_unit_of_work_factory),
            record_permanent_failure=RecordPermanentFailure(lifecycle_unit_of_work_factory),
            record_retryable_failure=RecordRetryableFailure(
                lifecycle_unit_of_work_factory, retry_policy
            ),
            poll_seconds=resolved_settings.worker_poll_seconds,
            lease_renewal_seconds=resolved_settings.worker_lease_renewal_seconds,
            shutdown_timeout_seconds=resolved_settings.worker_shutdown_timeout_seconds,
        )
        if current_thread() is main_thread():
            previous_sigterm = signal.signal(
                signal.SIGTERM,
                lambda _signum, _frame: runner.request_shutdown(),
            )
        runner.run_forever()
    finally:
        if current_thread() is main_thread() and previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        engine.dispose()
