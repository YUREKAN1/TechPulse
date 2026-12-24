"""Application-facing transaction boundary contract."""

from types import TracebackType
from typing import Protocol, Self


class UnitOfWork(Protocol):
    """One atomic application operation with commit/rollback on exit."""

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None: ...
