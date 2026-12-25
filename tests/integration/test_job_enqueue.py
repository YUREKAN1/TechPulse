from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier, Lock
from typing import cast
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

import techpulse.infrastructure.database.unit_of_work as unit_of_work_module
from techpulse.application.jobs import EnqueueJob, IdempotencyConflict
from techpulse.config import Settings
from techpulse.domain.job_payloads import ConfigurationReference, JobPayload, UnsafeJobPayload
from techpulse.domain.jobs import BackgroundJob, JobStatus
from techpulse.infrastructure.database.engine import create_database_engine
from techpulse.infrastructure.database.models.jobs import BackgroundJobRecord, JobAttemptRecord
from techpulse.infrastructure.database.repositories.jobs import SqlAlchemyJobRepository
from techpulse.infrastructure.database.session import create_session_factory
from techpulse.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork


def make_service(
    tmp_path: Path,
) -> tuple[EnqueueJob, Engine, sessionmaker[Session]]:
    engine = create_database_engine(
        Settings(database_url=SecretStr(f"sqlite:///{tmp_path / 'jobs.db'}"))
    )
    BackgroundJobRecord.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    service = EnqueueJob(lambda: SqlAlchemyUnitOfWork(sessions))
    return service, engine, sessions


def make_race_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[EnqueueJob, Engine, sessionmaker[Session], list[bool]]:
    service, engine, sessions = make_service(tmp_path)
    initial_lookup_barrier = Barrier(2)
    recovery_hits: list[bool] = []
    recovery_lock = Lock()

    class SynchronizedRepository(SqlAlchemyJobRepository):
        def __init__(self, session: Session) -> None:
            super().__init__(session)
            self._initial_lookup = True

        def _find(self, job_type: str, idempotency_key: str) -> BackgroundJobRecord | None:
            record = super()._find(job_type, idempotency_key)
            if self._initial_lookup:
                self._initial_lookup = False
                if record is None:
                    initial_lookup_barrier.wait(timeout=10)
            elif record is not None:
                with recovery_lock:
                    recovery_hits.append(True)
            return record

    monkeypatch.setattr(unit_of_work_module, "SqlAlchemyJobRepository", SynchronizedRepository)
    return service, engine, sessions, recovery_hits


def test_enqueue_idempotency_and_recurring_jobs(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        first = service("feed.poll", {"source": "a"}, idempotency_key="slot-1")
        duplicate = service("feed.poll", {"source": "a"}, idempotency_key="slot-1")
        assert duplicate.id == first.id
        assert duplicate.payload == first.payload
        assert duplicate.status is JobStatus.PENDING
        with pytest.raises(IdempotencyConflict):
            service("feed.poll", {"source": "b"}, idempotency_key="slot-1")
        recurring = service("feed.poll", {"source": "a"}, idempotency_key="slot-2")
        assert recurring.id != first.id

        with sessions.begin() as session:
            session.add(
                JobAttemptRecord(
                    job_id=first.id,
                    attempt_number=1,
                    started_at=datetime.now(UTC),
                    outcome="succeeded",
                    ended_at=datetime.now(UTC),
                )
            )
        with SqlAlchemyUnitOfWork(sessions) as unit:
            assert unit.session is not None
            unit.session.execute(
                text(
                    "UPDATE background_jobs SET status='succeeded', completed_at=CURRENT_TIMESTAMP "
                    "WHERE id=:id"
                ),
                {"id": first.id.hex},
            )
        completed_duplicate = service("feed.poll", {"source": "a"}, idempotency_key="slot-1")
        assert completed_duplicate.id == first.id
        assert completed_duplicate.status is JobStatus.SUCCEEDED
        with sessions() as session:
            stored = session.get(BackgroundJobRecord, first.id)
            assert stored is not None
            assert stored.payload == {"source": "a"}
            assert len(stored.attempts) == 1
    finally:
        engine.dispose()


def test_canonical_fingerprint_ignores_object_key_order(tmp_path: Path) -> None:
    service, engine, _ = make_service(tmp_path)
    try:
        first = service("x", {"a": 1, "b": {"c": 2}}, idempotency_key="k")
        second = service("x", {"b": {"c": 2}, "a": 1}, idempotency_key="k")
        assert first.id == second.id
    finally:
        engine.dispose()


def test_explicit_schedule_fingerprint_is_timezone_normalized_and_validated(
    tmp_path: Path,
) -> None:
    service, engine, _ = make_service(tmp_path)
    try:
        utc_schedule = datetime(2030, 1, 1, tzinfo=UTC)
        same_instant = datetime.fromisoformat("2030-01-01T05:30:00+05:30")
        first = service("x", {}, idempotency_key="scheduled", scheduled_at=utc_schedule)
        second = service("x", {}, idempotency_key="scheduled", scheduled_at=same_instant)
        assert first.id == second.id
        with pytest.raises(ValueError, match="scheduled_at must include a timezone"):
            service("x", {}, scheduled_at=datetime(2030, 1, 1))
    finally:
        engine.dispose()


def test_safe_configuration_reference_is_persisted_without_secret_value(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        reference = ConfigurationReference("TECHPULSE_SEARCH_API_KEY")
        job = service("search.poll", {"config": {"api_key": reference}})
        assert job.payload == {"config": {"api_key": reference}}
        with sessions() as session:
            record = session.get(BackgroundJobRecord, job.id)
            assert record is not None
            assert record.payload == {
                "config": {"api_key": {"$config_ref": "TECHPULSE_SEARCH_API_KEY"}}
            }
    finally:
        engine.dispose()


def test_mutated_reference_is_rejected_by_enqueue_without_leak_or_persistence(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    service, engine, sessions = make_service(tmp_path)
    secret = "sk_live_1234567890abcdefghijkl"
    try:
        reference = ConfigurationReference("TECHPULSE_SEARCH_API_KEY")
        object.__setattr__(reference, "name", secret)
        with pytest.raises(UnsafeJobPayload) as error:
            service("search.poll", {"api_key": reference})
        assert secret not in str(error.value)
        assert secret not in caplog.text
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(BackgroundJobRecord)) == 0
    finally:
        engine.dispose()


def test_mutated_reference_is_rejected_by_direct_repository_path(tmp_path: Path) -> None:
    _, engine, sessions = make_service(tmp_path)
    secret = "sk_live_1234567890abcdefghijkl"
    try:
        now = datetime.now(UTC)
        job = BackgroundJob(
            job_type="search.poll",
            payload={"api_key": ConfigurationReference("TECHPULSE_SEARCH_API_KEY")},
            created_at=now,
            scheduled_at=now,
            next_available_at=now,
        )
        reference = job.payload["api_key"]
        assert type(reference) is ConfigurationReference
        object.__setattr__(reference, "name", secret)
        with pytest.raises(UnsafeJobPayload) as error:
            with SqlAlchemyUnitOfWork(sessions) as unit:
                assert unit.jobs is not None
                unit.jobs.enqueue_or_get(job)
        assert secret not in str(error.value)
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(BackgroundJobRecord)) == 0
    finally:
        engine.dispose()


def test_enqueue_enforces_string_lengths_before_persistence(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        maxed = service("j" * 120, {}, idempotency_key="k" * 255)
        assert len(maxed.job_type) == 120
        with pytest.raises(ValueError, match="job_type must be at most 120 characters"):
            service("j" * 121, {})
        with pytest.raises(ValueError, match="idempotency_key must be at most 255 characters"):
            service("valid", {}, idempotency_key="k" * 256)
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(BackgroundJobRecord)) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "payload",
    [
        ["payload must be a mapping"],
        {"value": "sk_live_1234567890abcdefghijkl"},
        {"nested": [{"Authorization": "Bearer abcdefghijklmnop"}]},
        {"ApiKey": "ordinary-looking-secret-value"},
        {"nested": {"API_KEY": "ordinary-looking-secret-value"}},
        {"value": object()},
        {"value": {"unsupported": {1, 2, 3}}},
    ],
)
def test_unsafe_payloads_are_rejected_without_echo_or_logging(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, payload: object
) -> None:
    service, engine, _ = make_service(tmp_path)
    secret = "ordinary-looking-secret-value"
    try:
        with pytest.raises(ValueError) as error:
            service("safe.check", cast(JobPayload, payload))
        assert secret not in str(error.value)
        assert secret not in caplog.text
    finally:
        engine.dispose()


def test_conflict_rolls_back_and_uow_remains_usable(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        original = service("x", {"value": 1}, idempotency_key="same")
        with pytest.raises(IdempotencyConflict):
            service("x", {"value": 2}, idempotency_key="same")
        duplicate = service("x", {"value": 1}, idempotency_key="same")
        assert duplicate.id == original.id
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(BackgroundJobRecord)) == 1
    finally:
        engine.dispose()


def test_concurrent_duplicate_enqueue_exercises_unique_conflict_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, engine, sessions, recovery_hits = make_race_service(tmp_path, monkeypatch)
    try:

        def enqueue() -> UUID:
            return service("same", {"n": 1}, idempotency_key="same-key").id

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _: enqueue(), range(2)))
        assert ids[0] == ids[1]
        assert len(recovery_hits) == 1
        with sessions() as session:
            count = session.scalar(select(func.count()).select_from(BackgroundJobRecord))
            assert count == 1
    finally:
        engine.dispose()


def test_concurrent_conflicting_enqueue_has_one_winner_and_clean_uow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, engine, sessions, recovery_hits = make_race_service(tmp_path, monkeypatch)
    try:

        def enqueue(value: int) -> tuple[str, UUID | None]:
            try:
                job = service("same", {"n": value}, idempotency_key="same-key")
            except IdempotencyConflict:
                return "conflict", None
            return "created", job.id

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(enqueue, [1, 2]))
        created = [job_id for outcome, job_id in results if outcome == "created"]
        conflicts = [outcome for outcome, _ in results if outcome == "conflict"]
        assert len(created) == 1
        assert len(conflicts) == 1
        assert created[0] is not None
        assert len(recovery_hits) == 1
        with sessions() as session:
            records = session.scalars(select(BackgroundJobRecord)).all()
            assert len(records) == 1
            winner_payload = records[0].payload
        recovered = service("same", winner_payload, idempotency_key="same-key")
        assert recovered.id == created[0]
    finally:
        engine.dispose()


def test_attempt_relationship_and_constraints(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        job = service("sample", {}, idempotency_key="unique")
        with sessions.begin() as session:
            session.add(
                JobAttemptRecord(
                    job_id=job.id,
                    attempt_number=1,
                    started_at=datetime.now(UTC),
                    outcome="running",
                )
            )
        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add(
                    JobAttemptRecord(
                        job_id=job.id,
                        attempt_number=1,
                        started_at=datetime.now(UTC),
                        outcome="running",
                    )
                )
        with sessions() as session:
            stored = session.get(BackgroundJobRecord, job.id)
            assert stored is not None
            assert isinstance(stored.id, UUID)
            assert len(stored.attempts) == 1
    finally:
        engine.dispose()


def test_database_rejects_invalid_job_and_attempt_values(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        job = service("valid", {})
        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add(
                    BackgroundJobRecord(
                        job_type=" ",
                        status="unknown",
                        payload={},
                        created_at=datetime.now(UTC),
                        scheduled_at=datetime.now(UTC),
                        next_available_at=datetime.now(UTC),
                        max_attempts=0,
                    )
                )

        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add(
                    JobAttemptRecord(
                        job_id=job.id,
                        attempt_number=1,
                        started_at=datetime.now(UTC),
                        outcome="not_an_outcome",
                    )
                )
    finally:
        engine.dispose()


def test_database_enforces_unique_nullable_lease_token(tmp_path: Path) -> None:
    _, engine, sessions = make_service(tmp_path)
    try:
        token = UUID("00000000-0000-4000-8000-000000000001")
        now = datetime.now(UTC)
        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add_all(
                    [
                        BackgroundJobRecord(
                            job_type="first",
                            status="running",
                            payload={},
                            created_at=now,
                            scheduled_at=now,
                            next_available_at=now,
                            max_attempts=2,
                            attempt_count=1,
                            worker_id="worker-a",
                            lease_token=token,
                            lease_expires_at=now,
                        ),
                        BackgroundJobRecord(
                            job_type="second",
                            status="running",
                            payload={},
                            created_at=now,
                            scheduled_at=now,
                            next_available_at=now,
                            max_attempts=2,
                            attempt_count=1,
                            worker_id="worker-b",
                            lease_token=token,
                            lease_expires_at=now,
                        ),
                    ]
                )
    finally:
        engine.dispose()


def test_database_enforces_remaining_job_and_attempt_constraints(tmp_path: Path) -> None:
    service, engine, sessions = make_service(tmp_path)
    try:
        job = service("constraint-parent", {})
        now = datetime.now(UTC)

        def add_job(**overrides: object) -> None:
            values: dict[str, object] = {
                "job_type": "constraint-test",
                "status": "pending",
                "payload": {},
                "created_at": now,
                "scheduled_at": now,
                "next_available_at": now,
                "max_attempts": 3,
            }
            values.update(overrides)
            with sessions.begin() as session:
                session.add(BackgroundJobRecord(**values))

        with pytest.raises(IntegrityError):
            add_job(recovery_disposition="invalid")
        with pytest.raises(IntegrityError):
            add_job(attempt_count=-1)
        with pytest.raises(IntegrityError):
            add_job(attempt_count=4)
        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add(
                    JobAttemptRecord(
                        job_id=job.id,
                        attempt_number=0,
                        started_at=now,
                        outcome="running",
                    )
                )
        with pytest.raises(IntegrityError):
            with sessions.begin() as session:
                session.add(
                    JobAttemptRecord(
                        job_id=UUID("00000000-0000-4000-8000-000000000099"),
                        attempt_number=1,
                        started_at=now,
                        outcome="running",
                    )
                )
    finally:
        engine.dispose()


def test_failed_enqueue_transaction_rolls_back(tmp_path: Path) -> None:
    _, engine, sessions = make_service(tmp_path)
    try:
        now = datetime.now(UTC)
        job = BackgroundJob(
            job_type="rolled-back",
            payload={},
            created_at=now,
            scheduled_at=now,
            next_available_at=now,
            idempotency_key="rolled-back",
            request_fingerprint="0" * 64,
        )
        with pytest.raises(RuntimeError, match="force outer rollback"):
            with SqlAlchemyUnitOfWork(sessions) as unit:
                assert unit.jobs is not None
                unit.jobs.enqueue_or_get(job)
                raise RuntimeError("force outer rollback")
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(BackgroundJobRecord)) == 0
    finally:
        engine.dispose()
