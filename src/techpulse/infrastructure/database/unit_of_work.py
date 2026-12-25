"""SQLAlchemy unit of work with a fresh session for each operation."""

import sqlite3
from types import TracebackType
from typing import Literal, Self

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from techpulse.application.job_lifecycle import RetryableClaimContention
from techpulse.infrastructure.database.repositories.jobs import SqlAlchemyJobRepository


def _is_sqlite_lock_contention(session: Session, error: OperationalError) -> bool:
    if session.get_bind().dialect.name != "sqlite" or not session.info.get(
        "techpulse.sqlite_claim_contention_retry", False
    ):
        return False
    error_code = getattr(error.orig, "sqlite_errorcode", None)
    if error_code is not None:
        primary_code = error_code & 0xFF
        return primary_code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
    message = str(error.orig).lower()
    return "database is locked" in message or "database is busy" in message


class SqlAlchemyUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self.session: Session | None = None
        self.jobs: SqlAlchemyJobRepository | None = None

    def __enter__(self) -> Self:
        self.session = self._session_factory()
        self.session.begin()
        self.jobs = SqlAlchemyJobRepository(self.session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        session = self.session
        try:
            if session is not None and session.in_transaction():
                if exc_type is None:
                    try:
                        session.commit()
                    except OperationalError as error:
                        session.rollback()
                        if _is_sqlite_lock_contention(session, error):
                            raise RetryableClaimContention(
                                "SQLite lock contention while committing job claim"
                            ) from error
                        raise
                else:
                    session.rollback()
                    if isinstance(exc_value, OperationalError) and _is_sqlite_lock_contention(
                        session, exc_value
                    ):
                        raise RetryableClaimContention(
                            "SQLite lock contention while claiming job"
                        ) from exc_value
        finally:
            if session is not None:
                session.info.pop("techpulse.sqlite_claim_contention_retry", None)
                session.close()
                self.session = None
                self.jobs = None
        return False
