import json
import logging

import pytest

from techpulse.logging_config import configure_logging


def test_logging_outputs_structured_context_and_redacts_secrets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    logger = logging.getLogger("techpulse.test")
    logger.info(
        "connecting to %s password=%s token=%s",
        "postgresql+psycopg://user:actual-password@localhost/db",
        "actual-password-argument",
        "actual-token-argument",
        extra={
            "request_id": "req-123",
            "credentials": {
                "api_key": "actual-api-key",
                "nested": {"token": "actual-nested-token"},
            },
        },
    )
    try:
        raise ValueError("password=actual-exception-password token=actual-exception-token")
    except ValueError:
        logger.exception("request failed")

    output = capsys.readouterr().err.strip().splitlines()
    record = json.loads(output[0])
    exception_record = json.loads(output[1])

    assert record["severity"] == "INFO"
    assert record["logger"] == "techpulse.test"
    assert record["timestamp"]
    assert record["request_id"] == "req-123"
    assert record["credentials"] == {
        "api_key": "[REDACTED]",
        "nested": {"token": "[REDACTED]"},
    }
    assert "actual-password" not in "\n".join(output)
    assert "actual-token" not in "\n".join(output)
    assert "actual-api-key" not in "\n".join(output)
    assert "actual-nested-token" not in "\n".join(output)
    assert "actual-exception-password" not in "\n".join(output)
    assert "actual-exception-token" not in "\n".join(output)
    assert exception_record["severity"] == "ERROR"
    assert "password=[REDACTED]" in exception_record["exception"]


def test_logging_rejects_invalid_level() -> None:
    try:
        configure_logging("TRACE")
    except ValueError as error:
        assert "unsupported log level" in str(error)
    else:
        raise AssertionError("invalid logging level was accepted")
