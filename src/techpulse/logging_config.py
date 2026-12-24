"""Structured standard-library logging with sensitive-value redaction."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

_SECRET_FIELD = re.compile(
    r"(?:password|passwd|secret|token|api[_-]?key|authorization|database[_-]?url)",
    re.IGNORECASE,
)
_URL_CREDENTIALS = re.compile(r"(://[^:/\s]+:)[^@/\s]+(@)")
_KEY_VALUE_SECRET = re.compile(
    r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key|authorization)\s*[=:]\s*)"
    r"(?:(?:bearer|basic)\s+)?([^\s,;]+)"
)
_REDACTED = "[REDACTED]"


def redact(value: Any, field_name: str = "") -> Any:
    """Redact sensitive fields and credential-like text recursively."""
    if _SECRET_FIELD.search(field_name):
        return _REDACTED
    if isinstance(value, dict):
        return {key: redact(item, str(key)) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        redacted = _URL_CREDENTIALS.sub(rf"\1{_REDACTED}\2", value)
        return _KEY_VALUE_SECRET.sub(rf"\1{_REDACTED}", redacted)
    return value


class SecretRedactionFilter(logging.Filter):
    """Sanitize the message and extra fields before any formatter sees them."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        builtin_fields = logging.makeLogRecord({}).__dict__
        for key, value in tuple(record.__dict__.items()):
            if key not in builtin_fields:
                record.__dict__[key] = redact(value, key)
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per record with standard and contextual fields."""

    _BUILTIN_FIELDS = frozenset(logging.makeLogRecord({}).__dict__)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in self._BUILTIN_FIELDS and key not in {"message", "asctime"}:
                payload[key] = redact(value, key)
        if record.exc_text:
            payload["exception"] = redact(record.exc_text)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once with a redaction filter and JSON output."""
    numeric_level = logging.getLevelName(level.upper())
    if not isinstance(numeric_level, int):
        raise ValueError(f"unsupported log level: {level}")

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
