"""ORM mappings for durable job and attempt records."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from techpulse.infrastructure.database.base import Base

JOB_STATUSES = "'pending', 'running', 'retry_scheduled', 'succeeded', 'failed', 'cancelled'"
ATTEMPT_OUTCOMES = (
    "'running', 'succeeded', 'retryable_failure', 'permanent_failure', "
    "'lease_expired', 'cancelled', 'reconciliation_required'"
)
RECOVERY_DISPOSITIONS = "'none', 'reconcile', 'manual_intervention', 'safe_retry'"


class BackgroundJobRecord(Base):
    __tablename__ = "background_jobs"
    __table_args__ = (
        CheckConstraint("length(trim(job_type)) > 0", name="job_type_nonempty"),
        CheckConstraint("length(job_type) <= 120", name="job_type_max_length"),
        CheckConstraint(
            "idempotency_key IS NULL OR length(trim(idempotency_key)) > 0",
            name="idempotency_key_nonempty",
        ),
        CheckConstraint(
            "idempotency_key IS NULL OR length(idempotency_key) <= 255",
            name="idempotency_key_max_length",
        ),
        CheckConstraint(f"status IN ({JOB_STATUSES})", name="status_valid"),
        CheckConstraint(
            f"recovery_disposition IN ({RECOVERY_DISPOSITIONS})",
            name="recovery_disposition_valid",
        ),
        CheckConstraint("max_attempts > 0", name="max_attempts_positive"),
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        CheckConstraint("attempt_count <= max_attempts", name="attempt_count_within_limit"),
        CheckConstraint(
            "(status = 'running' AND worker_id IS NOT NULL AND lease_token IS NOT NULL "
            "AND lease_expires_at IS NOT NULL) OR (status != 'running' AND worker_id IS NULL "
            "AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="lease_matches_running_status",
        ),
        Index("uq_background_jobs_type_idempotency", "job_type", "idempotency_key", unique=True),
        Index("ix_background_jobs_eligibility", "status", "next_available_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    job_type: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    worker_id: Mapped[str | None] = mapped_column(String(200))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), unique=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_disposition: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    error_category: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(String(1000))
    idempotency_key: Mapped[str | None] = mapped_column(String(255))
    request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    correlation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))

    attempts: Mapped[list[JobAttemptRecord]] = relationship(back_populates="job")


class JobAttemptRecord(Base):
    __tablename__ = "job_attempts"
    __table_args__ = (
        CheckConstraint("attempt_number > 0", name="attempt_number_positive"),
        CheckConstraint(f"outcome IN ({ATTEMPT_OUTCOMES})", name="outcome_valid"),
        Index("uq_job_attempts_job_number", "job_id", "attempt_number", unique=True),
        Index("ix_job_attempts_job_started", "job_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("background_jobs.id", ondelete="RESTRICT"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(200))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(40), nullable=False, default="running")
    error_category: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(String(1000))
    retry_decision: Mapped[str | None] = mapped_column(String(32))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[BackgroundJobRecord] = relationship(back_populates="attempts")
