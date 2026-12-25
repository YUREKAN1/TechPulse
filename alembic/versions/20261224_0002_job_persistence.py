"""Add BackgroundJob and JobAttempt persistence."""

import sqlalchemy as sa
from alembic import op

revision = "20261224_0002"
down_revision = "20261224_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "background_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_type", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=200), nullable=True),
        sa.Column("lease_token", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_disposition", sa.String(length=32), nullable=False),
        sa.Column("error_category", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "length(trim(job_type)) > 0", name=op.f("ck_background_jobs_job_type_nonempty")
        ),
        sa.CheckConstraint(
            "length(job_type) <= 120", name=op.f("ck_background_jobs_job_type_max_length")
        ),
        sa.CheckConstraint(
            "idempotency_key IS NULL OR length(trim(idempotency_key)) > 0",
            name=op.f("ck_background_jobs_idempotency_key_nonempty"),
        ),
        sa.CheckConstraint(
            "idempotency_key IS NULL OR length(idempotency_key) <= 255",
            name=op.f("ck_background_jobs_idempotency_key_max_length"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'retry_scheduled', 'succeeded', 'failed', "
            "'cancelled')",
            name=op.f("ck_background_jobs_status_valid"),
        ),
        sa.CheckConstraint(
            "recovery_disposition IN ('none', 'reconcile', 'manual_intervention')",
            name=op.f("ck_background_jobs_recovery_disposition_valid"),
        ),
        sa.CheckConstraint(
            "max_attempts > 0", name=op.f("ck_background_jobs_max_attempts_positive")
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name=op.f("ck_background_jobs_attempt_count_nonnegative")
        ),
        sa.CheckConstraint(
            "attempt_count <= max_attempts",
            name=op.f("ck_background_jobs_attempt_count_within_limit"),
        ),
        sa.CheckConstraint(
            "(status = 'running' AND worker_id IS NOT NULL AND lease_token IS NOT NULL "
            "AND lease_expires_at IS NOT NULL) OR (status != 'running' AND worker_id IS NULL "
            "AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name=op.f("ck_background_jobs_lease_matches_running_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_background_jobs")),
        sa.UniqueConstraint("lease_token", name=op.f("uq_background_jobs_lease_token")),
    )
    op.create_index(
        "uq_background_jobs_type_idempotency",
        "background_jobs",
        ["job_type", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_background_jobs_eligibility",
        "background_jobs",
        ["status", "next_available_at", "created_at"],
        unique=False,
    )
    op.create_table(
        "job_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=200), nullable=True),
        sa.Column("lease_token", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=40), nullable=False),
        sa.Column("error_category", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("retry_decision", sa.String(length=32), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "attempt_number > 0", name=op.f("ck_job_attempts_attempt_number_positive")
        ),
        sa.CheckConstraint(
            "outcome IN ('running', 'succeeded', 'retryable_failure', 'permanent_failure', "
            "'lease_expired', 'cancelled', 'reconciliation_required')",
            name=op.f("ck_job_attempts_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["background_jobs.id"],
            name=op.f("fk_job_attempts_job_id_background_jobs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_attempts")),
    )
    op.create_index(
        "uq_job_attempts_job_number", "job_attempts", ["job_id", "attempt_number"], unique=True
    )
    op.create_index(
        "ix_job_attempts_job_started", "job_attempts", ["job_id", "started_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_job_attempts_job_started", table_name="job_attempts")
    op.drop_index("uq_job_attempts_job_number", table_name="job_attempts")
    op.drop_table("job_attempts")
    op.drop_index("ix_background_jobs_eligibility", table_name="background_jobs")
    op.drop_index("uq_background_jobs_type_idempotency", table_name="background_jobs")
    op.drop_table("background_jobs")
