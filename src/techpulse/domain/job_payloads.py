"""Safe, persistence-independent job payload values and serialization."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TypeAlias

CONFIG_REFERENCE_KEY = "$config_ref"
_CONFIG_REFERENCE_NAME = re.compile(r"TECHPULSE_[A-Z0-9_]{1,119}\Z")
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "credential",
    "apikey",
    "accesstoken",
    "refreshtoken",
    "authtoken",
    "authorization",
    "authentication",
    "privatekey",
    "clientkey",
    "token",
)
_CREDENTIAL_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----",
        r"\b(?:bearer|basic)\s+[A-Za-z0-9+/=_-]{8,}",
        r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
        r"\b(?:sk|rk)_live_[A-Za-z0-9]{12,}\b",
        r"\bsk-[A-Za-z0-9_-]{16,}\b",
        r"\bAIza[A-Za-z0-9_-]{30,}\b",
        r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
        r"\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*\S+",
        r"https?://[^\s/:@]+:[^\s/@]+@",
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
    )
)


class UnsafeJobPayload(ValueError):
    """Raised without including rejected payload contents."""


@dataclass(frozen=True, slots=True)
class ConfigurationReference:
    """Reference an environment/deployment setting without storing its value."""

    name: str

    def __post_init__(self) -> None:
        if type(self.name) is not str or not _CONFIG_REFERENCE_NAME.fullmatch(self.name):
            raise UnsafeJobPayload("configuration reference name is invalid")


JobPayloadValue: TypeAlias = (
    str
    | int
    | float
    | bool
    | None
    | ConfigurationReference
    | list["JobPayloadValue"]
    | dict[str, "JobPayloadValue"]
)
JobPayload: TypeAlias = dict[str, JobPayloadValue]
SerializedPayloadValue: TypeAlias = (
    str
    | int
    | float
    | bool
    | None
    | list["SerializedPayloadValue"]
    | dict[str, "SerializedPayloadValue"]
)
SerializedJobPayload: TypeAlias = dict[str, SerializedPayloadValue]


def validate_job_payload(payload: object) -> JobPayload:
    """Validate and copy safe JSON data, preserving typed configuration references.

    String values are for non-secret business data only. Common credential
    formats and credential assignments are rejected; secret values must be
    represented by ``ConfigurationReference`` objects.
    """
    if type(payload) is not dict:
        raise UnsafeJobPayload("job payload must be an object containing safe JSON values")
    return _validate_mapping(payload, 0)


def serialize_job_payload(payload: object) -> SerializedJobPayload:
    """Convert validated values to JSON, encoding references as a tagged object."""
    validated = validate_job_payload(payload)
    return _serialize_mapping(validated)


def deserialize_job_payload(payload: object) -> JobPayload:
    """Restore typed configuration references from persisted JSON payloads."""
    decoded = _decode_mapping(payload, 0)
    return validate_job_payload(decoded)


def _validate_mapping(value: dict[object, object], depth: int) -> JobPayload:
    if depth > 32:
        raise UnsafeJobPayload("job payload exceeds the supported nesting depth")
    result: JobPayload = {}
    for key, item in value.items():
        if type(key) is not str or _is_reserved_reference_key(key):
            raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")
        if isinstance(item, ConfigurationReference):
            result[key] = _copy_valid_configuration_reference(item)
        elif _is_sensitive_key(key):
            raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")
        else:
            result[key] = _validate_value(item, depth + 1)
    return result


def _validate_value(value: object, depth: int) -> JobPayloadValue:
    if depth > 32:
        raise UnsafeJobPayload("job payload exceeds the supported nesting depth")
    if isinstance(value, ConfigurationReference):
        return _copy_valid_configuration_reference(value)
    if type(value) is str:
        if _looks_like_credential(value):
            raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")
        return value
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")
        return value
    if value is None:
        return None
    if type(value) is list:
        return [_validate_value(item, depth + 1) for item in value]
    if type(value) is dict:
        return _validate_mapping(value, depth + 1)
    raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")


def _serialize_mapping(payload: JobPayload) -> SerializedJobPayload:
    return {key: _serialize_value(value) for key, value in payload.items()}


def _serialize_value(value: JobPayloadValue) -> SerializedPayloadValue:
    if isinstance(value, ConfigurationReference):
        reference = _copy_valid_configuration_reference(value)
        return {CONFIG_REFERENCE_KEY: reference.name}
    if type(value) is dict:
        return _serialize_mapping(value)
    if type(value) is list:
        return [_serialize_value(item) for item in value]
    if type(value) is str:
        return value
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        return value
    if value is None:
        return None
    raise UnsafeJobPayload("job payload contains an unsupported or unsafe value")


def _decode_mapping(value: object, depth: int) -> dict[str, object]:
    if depth > 32 or type(value) is not dict:
        raise UnsafeJobPayload("stored job payload has an invalid structure")
    if set(value) == {CONFIG_REFERENCE_KEY}:
        name = value[CONFIG_REFERENCE_KEY]
        if type(name) is not str:
            raise UnsafeJobPayload("stored configuration reference is invalid")
        return {"configuration_reference": ConfigurationReference(name)}
    decoded: dict[str, object] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise UnsafeJobPayload("stored job payload has an invalid structure")
        decoded[key] = _decode_value(item, depth + 1)
    return decoded


def _decode_value(value: object, depth: int) -> object:
    if type(value) is dict:
        decoded = _decode_mapping(value, depth)
        if set(value) == {CONFIG_REFERENCE_KEY}:
            return decoded["configuration_reference"]
        return decoded
    if type(value) is list:
        if depth > 32:
            raise UnsafeJobPayload("stored job payload exceeds the supported nesting depth")
        return [_decode_value(item, depth + 1) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _is_reserved_reference_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
    return normalized == "configref"


def _looks_like_credential(value: str) -> bool:
    return any(pattern.search(value) is not None for pattern in _CREDENTIAL_PATTERNS)


def _copy_valid_configuration_reference(value: object) -> ConfigurationReference:
    if type(value) is not ConfigurationReference:
        raise UnsafeJobPayload("configuration reference is invalid")
    name = value.name
    if type(name) is not str or not _CONFIG_REFERENCE_NAME.fullmatch(name):
        raise UnsafeJobPayload("configuration reference is invalid")
    return ConfigurationReference(name)
