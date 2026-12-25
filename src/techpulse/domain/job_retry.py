"""Pure retry-delay policy for background jobs."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from math import isfinite

MAX_RETRY_DELAY_SECONDS = 300.0


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Exponential backoff capped at 300 seconds with equal jitter."""

    initial_delay_seconds: float = 5.0
    maximum_delay_seconds: float = 300.0
    clock: Callable[[], datetime] = field(default=_utc_now, repr=False, compare=False)
    random_source: Callable[[], float] = field(default=random.random, repr=False, compare=False)

    def __post_init__(self) -> None:
        try:
            initial_is_valid = (
                isfinite(self.initial_delay_seconds) and self.initial_delay_seconds > 0
            )
            maximum_is_valid = (
                isfinite(self.maximum_delay_seconds) and self.maximum_delay_seconds > 0
            )
        except (OverflowError, TypeError):
            initial_is_valid = False
            maximum_is_valid = False
        if not initial_is_valid:
            raise ValueError("initial retry delay must be finite and positive")
        if not maximum_is_valid:
            raise ValueError("maximum retry delay must be finite and positive")
        if self.maximum_delay_seconds > MAX_RETRY_DELAY_SECONDS:
            raise ValueError("maximum retry delay cannot exceed 300 seconds")
        if self.maximum_delay_seconds < self.initial_delay_seconds:
            raise ValueError("maximum retry delay must be at least the initial retry delay")

    def delay_for_attempt(self, attempt_number: int) -> timedelta:
        """Return a deterministic-under-injection equal-jitter delay."""
        if isinstance(attempt_number, bool) or not isinstance(attempt_number, int):
            raise ValueError("attempt_number must be a positive integer")
        if attempt_number < 1:
            raise ValueError("attempt_number must be positive")

        cap = self.initial_delay_seconds
        doublings = 1
        while doublings < attempt_number and cap < self.maximum_delay_seconds:
            cap = min(self.maximum_delay_seconds, cap * 2)
            doublings += 1

        random_value = self.random_source()
        try:
            random_is_valid = isfinite(random_value) and 0.0 <= random_value <= 1.0
        except (OverflowError, TypeError):
            random_is_valid = False
        if not random_is_valid:
            raise ValueError("random source must return a value between zero and one")
        delay = cap / 2 + random_value * cap / 2
        return timedelta(seconds=delay)

    def next_available_at(self, attempt_number: int) -> datetime:
        """Return a UTC retry timestamp using the injected clock."""
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("retry clock must return a timezone-aware datetime")
        return now.astimezone(UTC) + self.delay_for_attempt(attempt_number)
