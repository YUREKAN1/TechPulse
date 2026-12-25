import pytest

from techpulse.domain.job_payloads import (
    CONFIG_REFERENCE_KEY,
    ConfigurationReference,
    UnsafeJobPayload,
    _serialize_value,
    serialize_job_payload,
    validate_job_payload,
)

SYNTHETIC_CREDENTIAL = "sk_live_1234567890abcdefghijkl"


def test_mutated_configuration_reference_is_revalidated_and_copied() -> None:
    reference = ConfigurationReference("TECHPULSE_SEARCH_API_KEY")
    object.__setattr__(reference, "name", SYNTHETIC_CREDENTIAL)

    with pytest.raises(UnsafeJobPayload) as error:
        validate_job_payload({"api_key": reference})

    assert SYNTHETIC_CREDENTIAL not in str(error.value)


def test_configuration_reference_subclass_is_rejected() -> None:
    class UnsafeReference(ConfigurationReference):
        def __post_init__(self) -> None:
            pass

    reference = UnsafeReference(SYNTHETIC_CREDENTIAL)
    with pytest.raises(UnsafeJobPayload) as error:
        validate_job_payload({"api_key": reference})

    assert SYNTHETIC_CREDENTIAL not in str(error.value)


def test_serialization_revalidates_mutated_configuration_reference() -> None:
    reference = ConfigurationReference("TECHPULSE_SEARCH_API_KEY")
    object.__setattr__(reference, "name", SYNTHETIC_CREDENTIAL)

    with pytest.raises(UnsafeJobPayload) as error:
        _serialize_value(reference)
    assert SYNTHETIC_CREDENTIAL not in str(error.value)

    with pytest.raises(UnsafeJobPayload) as error:
        serialize_job_payload({"api_key": reference})

    assert SYNTHETIC_CREDENTIAL not in str(error.value)


def test_valid_configuration_reference_is_copied_and_serialized() -> None:
    reference = ConfigurationReference("TECHPULSE_SEARCH_API_KEY")
    validated = validate_job_payload({"api_key": reference})
    canonical_reference = validated["api_key"]
    assert type(canonical_reference) is ConfigurationReference
    assert canonical_reference is not reference

    object.__setattr__(reference, "name", SYNTHETIC_CREDENTIAL)

    assert serialize_job_payload(validated) == {
        "api_key": {CONFIG_REFERENCE_KEY: "TECHPULSE_SEARCH_API_KEY"}
    }
