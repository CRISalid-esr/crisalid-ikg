"""
Integration tests (Neo4j) of person identifier ownership between the directory (cdb),
SoVisu+ user actions and the contributions path.

Directory: add-only, never deletes, never overrides a validated / authenticated identifier,
never re-links a canceled one with the same value.
SoVisu+: deletion = cancel (remembered), add re-uses a canceled relationship, overrides a
validated-only identifier, never touches an authenticated one.
An AgentIdentifier node is active for at most one person.
"""
import pytest

from app.errors.reference_owner_not_found_error import ReferenceOwnerNotFoundError
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.models.identifier_types import PersonIdentifierType
from app.models.people import Person
from app.services.people.people_service import PeopleService
from app.services.source_records.source_record_service import SourceRecordService
from app.signals import person_identifiers_updated, publications_to_be_updated, \
    person_identifier_removed, person_updated
from tests.identifier_graph_helpers import force_link_identifier, create_orphan_identifier, \
    person_links, person_links_of_type, node_holders, node_flags, assert_identifier_invariants, \
    create_internal_person, create_external_person, directory_update, recorded_signals

ORCID = PersonIdentifierType.ORCID.value
IDREF = PersonIdentifierType.IDREF.value
ORCID_A = "0000-0001-1111-1111"
ORCID_B = "0000-0002-2222-2222"
ORCID_C = "0000-0003-3333-3333"
IDREF_A = "111111111"
IDREF_B = "222222222"
TIMESTAMP = "2025-08-26T06:17:28.243Z"

X = "x@univ-domain.edu"
Y = "y@univ-domain.edu"
Z = "z@univ-domain.edu"


def _orcid(value: str) -> dict:
    return {"type": ORCID, "value": value}


def _idref(value: str) -> dict:
    return {"type": IDREF, "value": value}


def _person_dao():
    return AbstractDAOFactory().get_dao_factory("neo4j").get_dao(Person)


async def _active_values(person_uid: str, identifier_type: str) -> list[str]:
    person = await PeopleService().get_person(person_uid)
    return [identifier.value for identifier in person.identifiers
            if identifier.type.value == identifier_type]


# --------------------------------------------------------------------------------------------
# Directory (cdb) rules
# --------------------------------------------------------------------------------------------

async def test_directory_keeps_identifier_missing_from_update() -> None:
    """
    Given an unconfirmed orcid
    When a directory update no longer carries it
    Then it is kept (the directory never deletes)
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])

    await PeopleService().update_person(directory_update(person, []))

    assert await _active_values(person.uid, ORCID) == [ORCID_A]
    await assert_identifier_invariants()


async def test_directory_does_not_override_authenticated_identifier() -> None:
    """
    Given an authenticated orcid B
    When a directory update carries orcid A
    Then the person still only has B, authenticated, with its authentication date
    """
    person = await create_internal_person(X, [])
    service = PeopleService()
    await service.add_identifier(person.uid, ORCID, ORCID_B, True, TIMESTAMP)
    before = await node_flags(ORCID, ORCID_B)

    await service.update_person(directory_update(person, [_orcid(ORCID_A)]))

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_B, False)]
    assert links[0]["authenticated"] is True
    assert links[0]["authentication_date"] == before["authentication_date"]
    assert await node_holders(ORCID, ORCID_A) == []
    await assert_identifier_invariants()


async def test_directory_does_not_override_validated_idref() -> None:
    """
    Given a validated (not authenticated) idref B
    When a directory update carries idref A
    Then the person keeps B, validated
    """
    person = await create_internal_person(X, [_idref(IDREF_B)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, IDREF, IDREF_B, False, TIMESTAMP)

    await service.update_person(directory_update(person, [_idref(IDREF_A)]))

    links = await person_links_of_type(person.uid, IDREF)
    assert [(link["value"], link["validated"]) for link in links] == [(IDREF_B, True)]
    await assert_identifier_invariants()


async def test_directory_keeps_identifier_added_from_sovisu() -> None:
    """
    Given an identifier added from SoVisu+
    When a directory update does not carry it
    Then it is kept
    """
    person = await create_internal_person(X, [])
    service = PeopleService()
    await service.add_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)

    await service.update_person(directory_update(person, []))

    assert await _active_values(person.uid, ORCID) == [ORCID_A]


async def test_directory_replaces_unconfirmed_identifier_by_repointing() -> None:
    """
    Given an unconfirmed orcid B
    When a directory update carries orcid A
    Then the relationship is re-pointed to A and node B is left untouched (orphan)
    """
    person = await create_internal_person(X, [_orcid(ORCID_B)])

    await PeopleService().update_person(directory_update(person, [_orcid(ORCID_A)]))

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_A, False)]
    assert await node_flags(ORCID, ORCID_B) is not None
    assert await node_holders(ORCID, ORCID_B) == []
    await assert_identifier_invariants()


async def test_directory_update_with_only_ignored_values_sends_no_identifier_signal() -> None:
    """
    Given a validated orcid B
    When the directory sends orcid A (ignored)
    Then person_identifiers_updated / publications_to_be_updated are not sent
    """
    person = await create_internal_person(X, [_orcid(ORCID_B)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, ORCID, ORCID_B, False, TIMESTAMP)

    with recorded_signals(person_identifiers_updated, publications_to_be_updated) as records:
        await service.create_or_update_person(directory_update(person, [_orcid(ORCID_A)]))
        await service.update_person(directory_update(person, [_orcid(ORCID_A)]))

    assert records[person_identifiers_updated.name] == []
    assert records[publications_to_be_updated.name] == []


async def test_directory_same_values_as_validated_identifiers_send_no_identifier_signal() -> None:
    """
    Given validated / authenticated identifiers
    When the directory resends the same values without any flag
    Then person_identifiers_updated is not sent and the flags are kept
    """
    person = await create_internal_person(X, [_orcid(ORCID_A), _idref(IDREF_A)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, ORCID, ORCID_A, True, TIMESTAMP)
    await service.confirm_identifier(person.uid, IDREF, IDREF_A, False, TIMESTAMP)

    with recorded_signals(person_identifiers_updated, publications_to_be_updated) as records:
        await service.create_or_update_person(
            directory_update(person, [_orcid(ORCID_A), _idref(IDREF_A)]))

    assert records[person_identifiers_updated.name] == []
    assert records[publications_to_be_updated.name] == []
    links = {link["type"]: link for link in await person_links(person.uid)}
    assert links[ORCID]["authenticated"] is True
    assert links[IDREF]["validated"] is True


async def test_directory_new_identifier_sends_identifier_signal() -> None:
    """
    Given a person without orcid
    When the directory sends an orcid
    Then it is linked and person_identifiers_updated is sent
    """
    person = await create_internal_person(X, [])

    with recorded_signals(person_identifiers_updated) as records:
        await PeopleService().create_or_update_person(
            directory_update(person, [_orcid(ORCID_A)]))

    assert await _active_values(person.uid, ORCID) == [ORCID_A]
    assert len(records[person_identifiers_updated.name]) == 1


# --------------------------------------------------------------------------------------------
# SoVisu+ deletion (cancel)
# --------------------------------------------------------------------------------------------

async def test_user_removal_cancels_relationship() -> None:
    """
    Given a validated orcid
    When it is removed from SoVisu+
    Then the relationship is kept with canceled = true, the node loses its validated flag,
    the identifier is no longer read and the deletion signals are sent
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)

    with recorded_signals(person_identifier_removed, person_updated) as records:
        await service.remove_identifier(person.uid, ORCID, ORCID_A)

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"], link["validated"]) for link in links] == [
        (ORCID_A, True, False)]
    assert await _active_values(person.uid, ORCID) == []
    assert records[person_identifier_removed.name][0]["identifier_value"] == ORCID_A
    assert records[person_updated.name][0]["payload"] == person.uid


async def test_authenticated_identifier_is_immutable() -> None:
    """
    Given an authenticated orcid
    When SoVisu+ removes it or adds another orcid
    Then both are refused and nothing changes
    """
    person = await create_internal_person(X, [])
    service = PeopleService()
    await service.add_identifier(person.uid, ORCID, ORCID_A, True, TIMESTAMP)
    before = await person_links(person.uid)

    with pytest.raises(ValueError):
        await service.remove_identifier(person.uid, ORCID, ORCID_A)
    with pytest.raises(ValueError):
        await service.add_identifier(person.uid, ORCID, ORCID_B, False, TIMESTAMP)

    assert await person_links(person.uid) == before
    assert await node_holders(ORCID, ORCID_B) == []


async def test_directory_does_not_relink_canceled_identifier() -> None:
    """
    Given an orcid removed from SoVisu+
    When the directory sends the same orcid
    Then it stays canceled and person_identifiers_updated is not sent
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.remove_identifier(person.uid, ORCID, ORCID_A)

    with recorded_signals(person_identifiers_updated) as records:
        await service.create_or_update_person(directory_update(person, [_orcid(ORCID_A)]))

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_A, True)]
    assert records[person_identifiers_updated.name] == []


async def test_directory_new_value_reuses_canceled_relationship() -> None:
    """
    Given a validated orcid removed from SoVisu+
    When the directory sends another orcid
    Then the canceled relationship is re-pointed to it, active and unconfirmed
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)
    await service.remove_identifier(person.uid, ORCID, ORCID_A)

    await service.update_person(directory_update(person, [_orcid(ORCID_B)]))

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"], link["validated"]) for link in links] == [
        (ORCID_B, False, False)]
    await assert_identifier_invariants()


# --------------------------------------------------------------------------------------------
# SoVisu+ add
# --------------------------------------------------------------------------------------------

async def test_user_add_after_removal_repoints_canceled_relationship() -> None:
    """
    Given an orcid removed from SoVisu+
    When SoVisu+ adds another orcid
    Then the canceled relationship is re-pointed, re-activated, and the add signals are sent
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.remove_identifier(person.uid, ORCID, ORCID_A)

    with recorded_signals(publications_to_be_updated, person_updated) as records:
        await service.add_identifier(person.uid, ORCID, ORCID_B, True, TIMESTAMP,
                                     force_recompute=True)

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"], link["authenticated"]) for link in links] == [
        (ORCID_B, False, True)]
    assert records[publications_to_be_updated.name][0]["payload"]["force_recompute"] is True
    assert len(records[person_updated.name]) == 1
    await assert_identifier_invariants()


async def test_user_add_same_value_after_removal_reactivates() -> None:
    """
    Given an orcid removed from SoVisu+
    When SoVisu+ adds the same orcid back
    Then the relationship is re-activated with the message flags and the add signals are sent
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.remove_identifier(person.uid, ORCID, ORCID_A)

    with recorded_signals(publications_to_be_updated, person_updated) as records:
        await service.add_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"], link["validated"]) for link in links] == [
        (ORCID_A, False, True)]
    assert len(records[publications_to_be_updated.name]) == 1
    assert len(records[person_updated.name]) == 1


async def test_user_add_overrides_validated_only_identifier() -> None:
    """
    Given a validated (not authenticated) orcid A
    When SoVisu+ adds orcid B
    Then A is replaced by B (re-point), node A left untouched
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.confirm_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)

    await service.add_identifier(person.uid, ORCID, ORCID_B, False, TIMESTAMP)

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_B, False)]
    assert (await node_flags(ORCID, ORCID_A))["validated"] is True
    await assert_identifier_invariants()


async def test_user_add_same_value_as_active_identifier_confirms_it() -> None:
    """
    Given an unconfirmed orcid A
    When SoVisu+ adds orcid A
    Then it is confirmed in place (no duplicate relationship) and no new harvest is requested
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])

    with recorded_signals(publications_to_be_updated) as records:
        await PeopleService().add_identifier(person.uid, ORCID, ORCID_A, True, TIMESTAMP)

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["authenticated"]) for link in links] == [(ORCID_A, True)]
    for payload in records[publications_to_be_updated.name]:
        assert payload["payload"]["force_recompute"] is False


# --------------------------------------------------------------------------------------------
# Ownership across persons
# --------------------------------------------------------------------------------------------

async def test_value_active_on_another_internal_person() -> None:
    """
    Given orcid A active on internal person Y
    When the directory sends A for X, then SoVisu+ adds A for X
    Then the directory value is ignored, the SoVisu+ add refused, nothing changes
    """
    person_y = await create_internal_person(Y, [_orcid(ORCID_A)])
    person_x = await create_internal_person(X, [])
    service = PeopleService()

    await service.update_person(directory_update(person_x, [_orcid(ORCID_A)]))
    with pytest.raises(ValueError):
        await service.add_identifier(person_x.uid, ORCID, ORCID_A, False, TIMESTAMP)

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_y.uid, "canceled": False}]
    assert await person_links_of_type(person_x.uid, ORCID) == []


async def test_directory_creation_with_value_active_on_internal_person_is_ignored() -> None:
    """
    Given orcid A active on internal person Y
    When a person X is created by the directory with orcid A
    Then X is created without A
    """
    person_y = await create_internal_person(Y, [_orcid(ORCID_A)])
    person_x = await create_internal_person(X, [_orcid(ORCID_A)])

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_y.uid, "canceled": False}]
    assert await person_links_of_type(person_x.uid, ORCID) == []


@pytest.mark.parametrize("path", ["directory", "user"])
async def test_value_active_on_external_person_is_taken_over(path: str) -> None:
    """
    Given orcid A active on an external person
    When the directory sends A for X / SoVisu+ adds A for X
    Then A is linked to X and the external relationship is detached
    """
    external = await create_external_person("hal-ext-1", [_orcid(ORCID_A)])
    person_x = await create_internal_person(X, [])
    service = PeopleService()

    if path == "directory":
        await service.update_person(directory_update(person_x, [_orcid(ORCID_A)]))
    else:
        await service.add_identifier(person_x.uid, ORCID, ORCID_A, False, TIMESTAMP)

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_x.uid, "canceled": False}]
    assert await PeopleService().get_person(external.uid) is not None
    await assert_identifier_invariants()


async def test_contributions_path_skips_value_active_on_another_person() -> None:
    """
    Given orcid A active on internal person Y
    When the contributions path adds A to an external person
    Then it is not linked
    """
    person_y = await create_internal_person(Y, [_orcid(ORCID_A)])
    external = await create_external_person("hal-ext-2", [])

    await _person_dao().add_person_identifiers(external.uid, [_orcid(ORCID_A), _idref(IDREF_A)])

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_y.uid, "canceled": False}]
    assert [link["value"] for link in await person_links(external.uid)] == [IDREF_A]


async def test_external_person_creation_with_value_active_on_another_person() -> None:
    """
    Given orcid A active on internal person Y
    When an external person is created with orcid A
    Then the creation succeeds without linking A
    """
    person_y = await create_internal_person(Y, [_orcid(ORCID_A)])
    external = Person(uid="hal-ext-3", display_name="Ext", external=True,
                      identifiers=[_orcid(ORCID_A)])

    await PeopleService().create_person(external)

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_y.uid, "canceled": False}]


async def test_canceled_identifier_is_not_used_to_find_a_person() -> None:
    """
    Given an orcid canceled for X
    Then find_by_identifier, find_by_identifiers and find_candidates_by_identifiers ignore it
    and it does not attach harvested source records to X
    """
    person = await create_internal_person(X, [_orcid(ORCID_A)])
    await PeopleService().remove_identifier(person.uid, ORCID, ORCID_A)
    dao = _person_dao()

    assert await dao.find_by_identifier(PersonIdentifierType.ORCID, ORCID_A) is None
    assert await dao.find_by_identifiers([_orcid(ORCID_A)]) is None
    assert await dao.find_candidates_by_identifiers([_orcid(ORCID_A)]) == []
    harvested_for = Person(display_name="X", identifiers=[_orcid(ORCID_A)])
    with pytest.raises(ReferenceOwnerNotFoundError):
        # pylint: disable-next=protected-access
        await SourceRecordService()._handle_source_record_owner(harvested_for)


async def test_create_person_reuses_orphan_node_with_reset_flags() -> None:
    """
    Given an orphan AgentIdentifier node still flagged validated / authenticated
    When a person is created by the directory with that identifier
    Then there is no ConflictError and the node is linked unconfirmed
    """
    await create_orphan_identifier(ORCID, ORCID_A, validated=True, authenticated=True)

    person = await create_internal_person(X, [_orcid(ORCID_A)])

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["value"], link["validated"], link["authenticated"],
             link["authentication_date"]) for link in links] == [(ORCID_A, False, False, None)]


async def test_directory_links_orphan_node_with_reset_flags() -> None:
    """
    Given an orphan AgentIdentifier node still flagged validated / authenticated
    When the directory links it to an existing person
    Then the person gets it unconfirmed
    """
    person = await create_internal_person(X, [])
    await create_orphan_identifier(ORCID, ORCID_A, validated=True, authenticated=True)

    await PeopleService().update_person(directory_update(person, [_orcid(ORCID_A)]))

    links = await person_links_of_type(person.uid, ORCID)
    assert [(link["validated"], link["authenticated"]) for link in links] == [(False, False)]


# --------------------------------------------------------------------------------------------
# Canceled link of X on a node now held by Y
# --------------------------------------------------------------------------------------------

async def _x_canceled_y_validated_on_same_node() -> tuple[Person, Person]:
    """
    X removed orcid A in SoVisu+; Y then got A from the directory and validated it.
    """
    person_x = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.remove_identifier(person_x.uid, ORCID, ORCID_A)
    person_y = await create_internal_person(Y, [])
    await service.update_person(directory_update(person_y, [_orcid(ORCID_A)]))
    await service.confirm_identifier(person_y.uid, ORCID, ORCID_A, False, TIMESTAMP)
    assert await node_holders(ORCID, ORCID_A) == [
        {"uid": person_x.uid, "canceled": True}, {"uid": person_y.uid, "canceled": False}]
    await assert_identifier_invariants()
    return person_x, person_y


async def _assert_y_untouched(person_y: Person) -> None:
    links = await person_links_of_type(person_y.uid, ORCID)
    assert [(link["value"], link["canceled"], link["validated"]) for link in links] == [
        (ORCID_A, False, True)]


async def test_canceled_x_directory_new_free_value() -> None:
    """
    When the directory sends a free orcid B for X
    Then X's canceled relationship is re-pointed to B (active), Y and node A are untouched
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()

    with recorded_signals(person_identifiers_updated) as records:
        await PeopleService().create_or_update_person(
            directory_update(person_x, [_orcid(ORCID_B)]))

    links = await person_links_of_type(person_x.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_B, False)]
    await _assert_y_untouched(person_y)
    assert len(records[person_identifiers_updated.name]) == 1
    await assert_identifier_invariants()


async def test_canceled_x_directory_value_held_by_internal_person() -> None:
    """
    When the directory sends for X an orcid C active on internal person Z
    Then it is ignored: X stays canceled on A, Y and Z untouched
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()
    person_z = await create_internal_person(Z, [_orcid(ORCID_C)])

    await PeopleService().update_person(directory_update(person_x, [_orcid(ORCID_C)]))

    links = await person_links_of_type(person_x.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_A, True)]
    await _assert_y_untouched(person_y)
    assert await node_holders(ORCID, ORCID_C) == [{"uid": person_z.uid, "canceled": False}]
    await assert_identifier_invariants()


async def test_canceled_x_directory_value_held_by_external_person() -> None:
    """
    When the directory sends for X an orcid C active on an external person
    Then X takes it (re-point), the external relationship is detached, Y untouched
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()
    await create_external_person("hal-ext-4", [_orcid(ORCID_C)])

    await PeopleService().update_person(directory_update(person_x, [_orcid(ORCID_C)]))

    assert await node_holders(ORCID, ORCID_C) == [{"uid": person_x.uid, "canceled": False}]
    links = await person_links_of_type(person_x.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_C, False)]
    await _assert_y_untouched(person_y)
    await assert_identifier_invariants()


async def test_canceled_x_directory_same_value_stays_canceled() -> None:
    """
    When the directory resends orcid A for X
    Then X stays canceled, Y untouched
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()

    await PeopleService().update_person(directory_update(person_x, [_orcid(ORCID_A)]))

    links = await person_links_of_type(person_x.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_A, True)]
    await _assert_y_untouched(person_y)


async def test_canceled_x_user_readd_value_held_by_internal_person_refused() -> None:
    """
    When SoVisu+ adds orcid A back for X while internal Y holds it
    Then it is refused: a node is never active for two persons
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()

    with pytest.raises(ValueError):
        await PeopleService().add_identifier(person_x.uid, ORCID, ORCID_A, False, TIMESTAMP)

    links = await person_links_of_type(person_x.uid, ORCID)
    assert [(link["value"], link["canceled"]) for link in links] == [(ORCID_A, True)]
    await _assert_y_untouched(person_y)
    await assert_identifier_invariants()


async def test_canceled_x_second_removal_does_not_touch_holder_flags() -> None:
    """
    When SoVisu+ removes orcid A again for X
    Then it is refused (nothing active to cancel) and Y's validated flag is kept
    """
    person_x, person_y = await _x_canceled_y_validated_on_same_node()

    with pytest.raises(ValueError):
        await PeopleService().remove_identifier(person_x.uid, ORCID, ORCID_A)

    await _assert_y_untouched(person_y)


async def test_canceled_external_holder_on_same_node_is_taken_over_by_reactivation() -> None:
    """
    Given X canceled orcid A, then an external person got A
    When SoVisu+ adds A back for X
    Then X's relationship is re-activated and the external one detached
    """
    person_x = await create_internal_person(X, [_orcid(ORCID_A)])
    service = PeopleService()
    await service.remove_identifier(person_x.uid, ORCID, ORCID_A)
    external = await create_external_person("hal-ext-5", [])
    await _person_dao().add_person_identifiers(external.uid, [_orcid(ORCID_A)])
    assert await node_holders(ORCID, ORCID_A) == [
        {"uid": external.uid, "canceled": False}, {"uid": person_x.uid, "canceled": True}]

    await service.add_identifier(person_x.uid, ORCID, ORCID_A, False, TIMESTAMP)

    assert await node_holders(ORCID, ORCID_A) == [{"uid": person_x.uid, "canceled": False}]
    await assert_identifier_invariants()


# --------------------------------------------------------------------------------------------
# Full lifecycle
# --------------------------------------------------------------------------------------------

async def test_identifier_lifecycle_between_directory_and_sovisu() -> None:
    """
    Sequence of directory reloads and SoVisu+ actions on one person, checking the stored
    state, the identifier signals and the graph invariants after each step.
    """
    person = await create_internal_person(X, [])
    service = PeopleService()

    async def directory(values: list[str]) -> int:
        with recorded_signals(person_identifiers_updated) as records:
            await service.create_or_update_person(
                directory_update(person, [_orcid(value) for value in values]))
        await assert_identifier_invariants()
        return len(records[person_identifiers_updated.name])

    async def state() -> list[tuple]:
        return [(link["value"], link["canceled"], link["validated"], link["authenticated"])
                for link in await person_links_of_type(person.uid, ORCID)]

    # SoVisu+ adds A; directory without orcid keeps it
    await service.add_identifier(person.uid, ORCID, ORCID_A, False, TIMESTAMP)
    assert await directory([]) == 0
    assert await state() == [(ORCID_A, False, True, False)]
    # directory with B: A validated wins
    assert await directory([ORCID_B]) == 0
    assert await state() == [(ORCID_A, False, True, False)]
    # SoVisu+ deletes A; directory with A: stays canceled
    await service.remove_identifier(person.uid, ORCID, ORCID_A)
    assert await directory([ORCID_A]) == 0
    assert await state() == [(ORCID_A, True, False, False)]
    # directory with B: canceled relationship re-used, B unconfirmed
    assert await directory([ORCID_B]) == 1
    assert await state() == [(ORCID_B, False, False, False)]
    # directory with C: unconfirmed B replaced
    assert await directory([ORCID_C]) == 1
    assert await state() == [(ORCID_C, False, False, False)]
    # SoVisu+ authenticates A: overrides unconfirmed C
    await service.add_identifier(person.uid, ORCID, ORCID_A, True, TIMESTAMP)
    assert await state() == [(ORCID_A, False, True, True)]
    # directory with C: ignored; SoVisu+ cannot remove nor replace A
    assert await directory([ORCID_C]) == 0
    with pytest.raises(ValueError):
        await service.remove_identifier(person.uid, ORCID, ORCID_A)
    with pytest.raises(ValueError):
        await service.add_identifier(person.uid, ORCID, ORCID_B, True, TIMESTAMP)
    assert await state() == [(ORCID_A, False, True, True)]
