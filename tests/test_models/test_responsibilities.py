from datetime import date

import pytest
from pydantic import ValidationError

from app.models.lookups.agent_reference import AgentReference
from app.models.responsibilities import Responsibility


def _responsibility(**values) -> Responsibility:
    return Responsibility(**({
        "uid": "00000000-0000-4000-8000-000000000001",
        "person": {"uid": "local-jdoe"},
        "organization": {"uid": "local-U123"},
        "position": {"generic_code": "D30"},
        "source": "cli",
    } | values))


@pytest.mark.parametrize("start, end", [
    (None, None),
    (date(2025, 1, 1), None),
    (None, date(2025, 1, 1)),
    (date(2025, 1, 1), date(2025, 1, 1)),
    (date(2025, 1, 1), date(2025, 1, 2)),
])
def test_consistent_dates_are_accepted(start, end):
    """Dates are optional, and a responsibility may last one day"""
    responsibility = _responsibility(start_date=start, end_date=end)
    assert (responsibility.start_date, responsibility.end_date) == (start, end)


def test_start_after_end_is_rejected():
    """A responsibility cannot start after its end"""
    with pytest.raises(ValidationError, match="2025-01-02 is after the end date 2025-01-01"):
        _responsibility(start_date=date(2025, 1, 2), end_date=date(2025, 1, 1))


@pytest.mark.parametrize("labels", [
    [{"value": "Un", "language": "fr"}, {"value": "Deux", "language": "fr"}],
    [{"value": " ", "language": "fr"}],
    [{"value": "Un", "language": "French"}],
])
def test_invalid_labels_are_rejected(labels):
    """Labels are not empty, have a language code, and there is one per language at most"""
    with pytest.raises(ValidationError):
        _responsibility(labels=labels)


def test_reference_from_identifier():
    """Only the first colon separates the type from the value"""
    reference = AgentReference.from_identifier("oscar:oscar:person:12")
    assert reference == AgentReference(
        identifier_type="oscar", identifier_value="oscar:person:12")
    assert str(reference) == "oscar:oscar:person:12"


@pytest.mark.parametrize("identifier", ["U123", "local:", ":U123", ""])
def test_malformed_identifier_is_rejected(identifier):
    """An identifier needs a type and a value"""
    with pytest.raises(ValueError, match="TYPE:VALUE"):
        AgentReference.from_identifier(identifier)


@pytest.mark.parametrize("values", [
    {},
    {"uid": " "},
    {"uid": "local-jdoe", "identifier_type": "local", "identifier_value": "jdoe"},
    {"uid": "local-jdoe", "identifier_type": "local"},
    {"identifier_type": "local"},
    {"identifier_value": "jdoe"},
    {"identifier_type": "local", "identifier_value": ""},
])
def test_reference_is_either_a_uid_or_an_identifier(values):
    """A reference that is empty, incomplete or double is rejected"""
    with pytest.raises(ValidationError):
        AgentReference(**values)
