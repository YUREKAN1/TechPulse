"""SQLAlchemy unit of work with a fresh session for each operation."""

from types import TracebackType
from typing import Literal, Self

from sqlalchemy.orm import Session, sessionmaker


class SqlAlchemyUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self.session: Session | None = None

    def __enter__(self) -> Self:
        self.session = self._session_factory()
        self.session.begin()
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
                    session.commit()
                else:
                    session.rollback()
        finally:
            if session is not None:
                session.close()
                self.session = None
        return False
