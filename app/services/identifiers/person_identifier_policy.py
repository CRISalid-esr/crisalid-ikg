"""
Ownership rules for person identifiers coming from the directory (cdb) or from SoVisu+.

Pure decision logic: given the person's existing HAS_IDENTIFIER relationships of a type
(active and canceled) and the other persons actively holding the incoming value, decide what
to do with an incoming identifier. The PersonDAO executes the returned action.

States of an identifier relationship:
- canceled: the HAS_IDENTIFIER relationship has canceled = true (deletion remembered);
- active: not canceled, then unconfirmed, validated or authenticated (node flags).
"""
from dataclasses import dataclass
from enum import Enum
from typing import Any


class IdentifierSource(Enum):
    """Where an incoming person identifier comes from"""
    DIRECTORY = "directory"
    USER = "user"


class IdentifierActionKind(Enum):
    """What to do with an incoming person identifier"""
    # nothing to write (same value already stored, active or canceled)
    KEEP = "keep"
    # incoming value discarded (logged)
    IGNORE = "ignore"
    # incoming value refused (error reported to the caller)
    REFUSE = "refuse"
    # new relationship to the node of the incoming value
    LINK = "link"
    # existing relationship of the same type moved onto the node of the incoming value
    REPOINT = "repoint"
    # canceled relationship to the same value made active again
    REACTIVATE = "reactivate"
    # flags of the active relationship to the same value upgraded
    CONFIRM = "confirm"


@dataclass(frozen=True)
class IdentifierLink:
    """A HAS_IDENTIFIER relationship of a person, with the flags of its node"""
    type: str
    value: str
    canceled: bool = False
    validated: bool = False
    authenticated: bool = False
    authentication_date: Any = None

    @property
    def active(self) -> bool:
        """Not canceled"""
        return not self.canceled

    @property
    def confirmed(self) -> bool:
        """Validated or authenticated"""
        return self.validated or self.authenticated


@dataclass(frozen=True)
class IdentifierOwner:
    """Another person actively holding an identifier"""
    uid: str
    external: bool


@dataclass(frozen=True)
class IdentifierAction:
    """Decision for one incoming identifier"""
    kind: IdentifierActionKind
    previous_value: str | None = None
    detach_external_owners: bool = False
    reason: str = ""

    @property
    def activates(self) -> bool:
        """The action makes a relationship active (and resets the node flags)"""
        return self.kind in (IdentifierActionKind.LINK,
                             IdentifierActionKind.REPOINT,
                             IdentifierActionKind.REACTIVATE)


def decide_identifier_action(  # pylint: disable=too-many-return-statements
        source: IdentifierSource,
        value: str,
        links_of_type: list[IdentifierLink],
        other_owners: list[IdentifierOwner],
        person_external: bool = False,
) -> IdentifierAction:
    """
    Decide what to do with an incoming identifier of a given type.

    :param source: directory (cdb) or user (SoVisu+)
    :param value: incoming identifier value
    :param links_of_type: the person's relationships of the incoming type (active and canceled)
    :param other_owners: other persons holding the incoming value through an active relationship
    :param person_external: whether the target person is external
    :return: the action to apply
    """
    active = next((link for link in links_of_type if link.active), None)
    same_value = [link for link in links_of_type if link.value == value]
    same_active = next((link for link in same_value if link.active), None)
    canceled = [link for link in links_of_type if link.canceled]

    if source is IdentifierSource.DIRECTORY and same_value:
        # same type and value: active -> flags kept; canceled -> the deletion is remembered
        return IdentifierAction(IdentifierActionKind.KEEP)
    if source is IdentifierSource.USER and same_active is not None:
        return IdentifierAction(IdentifierActionKind.CONFIRM)

    ownership = _ownership_decision(source, other_owners, person_external)
    if ownership is not None:
        return ownership
    detach = any(owner.external for owner in other_owners)

    if active is not None:
        if active.authenticated:
            return _discard(source, f"authenticated {active.type} {active.value} is immutable")
        if active.validated and source is IdentifierSource.DIRECTORY:
            return _discard(source, f"validated {active.type} {active.value} wins over "
                                    f"the directory")
        return IdentifierAction(IdentifierActionKind.REPOINT, previous_value=active.value,
                                detach_external_owners=detach)
    if same_value:
        # user source: canceled relationship to the same value
        return IdentifierAction(IdentifierActionKind.REACTIVATE, detach_external_owners=detach)
    if canceled:
        return IdentifierAction(IdentifierActionKind.REPOINT, previous_value=canceled[0].value,
                                detach_external_owners=detach)
    return IdentifierAction(IdentifierActionKind.LINK, detach_external_owners=detach)


def _ownership_decision(source: IdentifierSource, other_owners: list[IdentifierOwner],
                        person_external: bool) -> IdentifierAction | None:
    """
    Value already active on other persons: an internal holder keeps it; an external holder
    loses it to an internal person; an external person never takes it from anyone.
    """
    if not other_owners:
        return None
    holders = ", ".join(sorted(owner.uid for owner in other_owners))
    if person_external:
        return _discard(source, f"value already active on {holders}")
    internal = [owner.uid for owner in other_owners if not owner.external]
    if internal:
        return _discard(source, f"value already active on internal person(s) "
                                f"{', '.join(sorted(internal))}")
    return None


def _discard(source: IdentifierSource, reason: str) -> IdentifierAction:
    """Directory values are ignored, user values are refused"""
    kind = IdentifierActionKind.IGNORE if source is IdentifierSource.DIRECTORY \
        else IdentifierActionKind.REFUSE
    return IdentifierAction(kind, reason=reason)


def active_identifier_keys(links: list[IdentifierLink]) -> set[tuple[str, str]]:
    """(type, value) pairs of the active relationships"""
    return {(link.type, link.value) for link in links if link.active}
