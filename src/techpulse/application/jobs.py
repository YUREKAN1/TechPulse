"""Job enqueue use case and persistence-facing protocols."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from techpulse.domain.job_payloads import JobPayload, serialize_job_payload, validate_job_payload
from techpulse.domain.jobs import BackgroundJob


class IdempotencyConflict(ValueError):
    """Raised when an idempotency key is reused for a different request."""


class JobRepository(Protocol):
    def enqueue_or_get(self, job: BackgroundJob) -> BackgroundJob: ...


class EnqueueUnitOfWork(Protocol):
    @property
    def jobs(self) -> JobRepository | None: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None: ...


class EnqueueJob:
    def __init__(self, unit_of_work_factory: Callable[[], EnqueueUnitOfWork]) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    @staticmethod
    def fingerprint(payload: JobPayload, max_attempts: int, scheduled_at: datetime | None) -> str:
        if scheduled_at is not None and (
            scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None
        ):
            raise ValueError("scheduled_at must include a timezone")
        canonical = json.dumps(
            {
                "payload": serialize_job_payload(payload),
                "max_attempts": max_attempts,
                "scheduled_at": (
                    scheduled_at.astimezone(UTC).isoformat() if scheduled_at is not None else None
                ),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def __call__(
        self,
        job_type: str,
        payload: JobPayload,
        *,
        idempotency_key: str | None = None,
        scheduled_at: datetime | None = None,
        max_attempts: int = 5,
        correlation_id: UUID | None = None,
    ) -> BackgroundJob:
        normalized_type = job_type.strip()
        if not normalized_type:
            raise ValueError("job_type must not be empty")
        if len(normalized_type) > 120:
            raise ValueError("job_type must be at most 120 characters")
        if idempotency_key is not None and not idempotency_key.strip():
            raise ValueError("idempotency_key must not be empty")
        if idempotency_key is not None and len(idempotency_key) > 255:
            raise ValueError("idempotency_key must be at most 255 characters")
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        now = datetime.now(UTC)
        safe_payload = validate_job_payload(payload)
        fingerprint = self.fingerprint(safe_payload, max_attempts, scheduled_at)
        scheduled = scheduled_at.astimezone(UTC) if scheduled_at is not None else now
        candidate = BackgroundJob(
            job_type=normalized_type,
            payload=safe_payload,
            created_at=now,
            scheduled_at=scheduled,
            next_available_at=max(now, scheduled),
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint if idempotency_key is not None else None,
            correlation_id=correlation_id,
        )
        with self._unit_of_work_factory() as unit_of_work:
            if unit_of_work.jobs is None:
                raise RuntimeError("unit of work did not initialize its job repository")
            existing_or_new = unit_of_work.jobs.enqueue_or_get(candidate)
            if (
                idempotency_key is not None
                and existing_or_new.id != candidate.id
                and existing_or_new.request_fingerprint != fingerprint
            ):
                raise IdempotencyConflict(
                    "idempotency key already exists for a different job request"
                )
            return existing_or_new
