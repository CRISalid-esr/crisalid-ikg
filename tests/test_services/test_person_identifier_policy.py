"""
Unit tests of the person identifier ownership rules (decision tables, no database).
"""
import pytest

from app.services.identifiers.person_identifier_policy import IdentifierSource, \
    IdentifierLink, IdentifierOwner, IdentifierActionKind, decide_identifier_action

DIRECTORY = IdentifierSource.DIRECTORY
USER = IdentifierSource.USER
K = IdentifierActionKind

UNCONFIRMED = IdentifierLink("orcid", "A")
VALIDATED = IdentifierLink("orcid", "A", validated=True)
AUTHENTICATED = IdentifierLink("orcid", "A", validated=True, authenticated=True)
CANCELED = IdentifierLink("orcid", "A", canceled=True)

INTERNAL = IdentifierOwner("local-other", external=False)
EXTERNAL = IdentifierOwner("hal-ext", external=True)


@pytest.mark.parametrize("source, existing, expected, previous", [
    (DIRECTORY, [], K.LINK, None),
    (DIRECTORY, [UNCONFIRMED], K.REPOINT, "A"),
    (DIRECTORY, [VALIDATED], K.IGNORE, None),
    (DIRECTORY, [AUTHENTICATED], K.IGNORE, None),
    (DIRECTORY, [CANCELED], K.REPOINT, "A"),
    (USER, [], K.LINK, None),
    (USER, [UNCONFIRMED], K.REPOINT, "A"),
    (USER, [VALIDATED], K.REPOINT, "A"),
    (USER, [AUTHENTICATED], K.REFUSE, None),
    (USER, [CANCELED], K.REPOINT, "A"),
])
def test_different_value_decision_table(source, existing, expected, previous):
    """Existing relationship of the same type, incoming value B differs from A."""
    action = decide_identifier_action(source, "B", existing, [])
    assert action.kind is expected
    assert action.previous_value == previous


@pytest.mark.parametrize("source, existing, expected", [
    (DIRECTORY, [UNCONFIRMED], K.KEEP),
    (DIRECTORY, [AUTHENTICATED], K.KEEP),
    (DIRECTORY, [CANCELED], K.KEEP),
    (USER, [VALIDATED], K.CONFIRM),
    (USER, [CANCELED], K.REACTIVATE),
])
def test_same_value_decision_table(source, existing, expected):
    """Existing relationship of the same type and the same value A."""
    assert decide_identifier_action(source, "A", existing, []).kind is expected


@pytest.mark.parametrize("source, owner, expected, detach", [
    (DIRECTORY, INTERNAL, K.IGNORE, False),
    (USER, INTERNAL, K.REFUSE, False),
    (DIRECTORY, EXTERNAL, K.LINK, True),
    (USER, EXTERNAL, K.LINK, True),
])
def test_value_active_on_another_person(source, owner, expected, detach):
    """Incoming value already active on another person."""
    action = decide_identifier_action(source, "B", [], [owner])
    assert action.kind is expected
    assert action.detach_external_owners is detach


@pytest.mark.parametrize("source", [DIRECTORY, USER])
def test_external_person_never_takes_an_active_value(source):
    """An external person never takes a value active on another person."""
    action = decide_identifier_action(source, "B", [], [EXTERNAL], person_external=True)
    assert action.kind in (K.IGNORE, K.REFUSE)


def test_user_reactivation_refused_when_value_active_on_internal_person():
    """
    Person X canceled A, person Y (internal) now holds A: re-adding A for X is refused,
    otherwise the node would have two active relationships.
    """
    action = decide_identifier_action(USER, "A", [CANCELED], [INTERNAL])
    assert action.kind is K.REFUSE


def test_user_reactivation_takes_value_from_external_person():
    """Same as above with an external holder: X re-activates and the holder is detached."""
    action = decide_identifier_action(USER, "A", [CANCELED], [EXTERNAL])
    assert action.kind is K.REACTIVATE
    assert action.detach_external_owners is True


def test_directory_canceled_same_value_held_by_other_person_stays_canceled():
    """The deletion is remembered whatever happened to the node since."""
    assert decide_identifier_action(DIRECTORY, "A", [CANCELED], [INTERNAL]).kind is K.KEEP


def test_directory_ignores_value_active_on_internal_person_before_replacing():
    """An unconfirmed identifier is not replaced by a value held by another internal person."""
    assert decide_identifier_action(DIRECTORY, "B", [UNCONFIRMED], [INTERNAL]).kind is K.IGNORE


def test_authenticated_identifier_not_overridden_even_by_external_value():
    """An external holder of the incoming value does not unlock an authenticated identifier."""
    action = decide_identifier_action(DIRECTORY, "B", [AUTHENTICATED], [EXTERNAL])
    assert action.kind is K.IGNORE
    assert action.detach_external_owners is False
