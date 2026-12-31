import pytest
from neo4j.exceptions import ConstraintError

from app.models.agent_identifiers import OrganizationIdentifier, PersonIdentifier
from app.models.identifier_types import OrganizationIdentifierType, PersonIdentifierType
from app.models.literal import Literal
from app.models.organization_unit import OrganizationBase, Team
from app.models.people import Person
from tests.fixtures.public_identifier_fixtures import FORGED, is_uuid4, set_public_id, \
    stored_public_id
from tests.fixtures.responsibility_fixtures import create_organization, create_person, \
    get_dao, run_query

pytestmark = pytest.mark.usefixtures("constraints")


def _person(uid: str = "local-jdoe", **values) -> Person:
    return Person(**{"uid": uid, "display_name": "Jane Doe", "identifiers": []} | values)


def _team(**values) -> Team:
    return Team(long_labels=[Literal(value="Équipe", language="fr")],
                identifiers=[OrganizationIdentifier(
                    type=OrganizationIdentifierType.LOCAL, value="T1")], **values)


async def test_duplicates_are_refused():
    """Neither two persons nor two units can have the same public identifier"""
    for first, second in (
            (await create_person("a", "A"), await create_person("b", "B")),
            (await create_organization("Team", "A", local="T1"),
             await create_organization("Team", "B", local="T2"))):
        with pytest.raises(ConstraintError):
            await set_public_id(second, await stored_public_id(first))


async def test_external_agents_have_none():
    """Several nodes of each label can exist without public identifier"""
    uids = [await create_person("a", "A", external=True),
            await create_person("b", "B", external=True),
            await create_organization("Institution", "A", external=True, uai="0123456X"),
            await create_organization("Institution", "B", external=True, uai="0123457Y")]
    for uid in uids:
        rows = await run_query("MATCH (n {uid: $uid}) RETURN keys(n) AS keys", uid=uid)
        assert "public_id" not in rows[0]["keys"]


async def test_created_persons():
    """Internal persons have distinct values, set on the object and read from the graph"""
    persons = [_person("local-a", public_id=FORGED), _person("local-b")]
    for person in persons:
        await get_dao(Person).create(person)
        assert is_uuid4(person.public_id)
        assert person.public_id == await stored_public_id(person.uid)
        assert (await get_dao(Person).get(person.uid)).public_id == person.public_id
    assert len({FORGED, *(person.public_id for person in persons)}) == 3


async def test_created_external_person_loses_received_value():
    """A received value is neither stored nor kept on the object"""
    person = _person(external=True, public_id=FORGED)
    await get_dao(Person).create(person)
    assert person.public_id is None
    assert await stored_public_id(person.uid) is None


async def test_identifier_flags_of_created_person():
    """Identifiers are created with the same flags as before"""
    await get_dao(Person).create(_person(identifiers=[
        PersonIdentifier(type=PersonIdentifierType.LOCAL, value="jdoe"),
        PersonIdentifier(type=PersonIdentifierType.IDREF, value="123456789", validated=True),
        PersonIdentifier(type=PersonIdentifierType.ORCID, value="0000-0001-2345-6789",
                         authenticated=True, authentication_date="2025-01-01T00:00:00Z")]))
    rows = await run_query(
        "MATCH (:Person {uid: 'local-jdoe'})-[:HAS_IDENTIFIER]->(i) "
        "RETURN i.type AS type, i.validated AS validated, i.authenticated AS authenticated, "
        "i.authentication_date IS NOT NULL AS dated")
    assert {row["type"]: (row["validated"], row["authenticated"], row["dated"])
            for row in rows} == {
               "local": (False, False, False),
               "idref": (True, False, False),
               "orcid": (True, True, True)}


async def test_updated_person_keeps_value():
    """An update, external or not, never changes an existing value"""
    person = _person()
    await get_dao(Person).create(person)
    original = person.public_id
    for external in (False, True, False):
        updated = _person(display_name="J. Doe", external=external, public_id=FORGED)
        await get_dao(Person).update(updated)
        assert updated.public_id == original
        assert await stored_public_id(person.uid) == original


@pytest.mark.parametrize("operation", ["update", "create_or_update"])
async def test_external_person_becomes_internal(operation: str):
    """The missing value is assigned"""
    uid = "orcid-0000-0002-1825-0097"
    await get_dao(Person).create(_person(uid, external=True))
    person = _person(uid)
    await getattr(get_dao(Person), operation)(person)
    assert is_uuid4(person.public_id)
    assert await stored_public_id(uid) == person.public_id


@pytest.mark.parametrize(
    "label", ["ResearchUnit", "Institution", "InstitutionSubdivision", "DoctoralSchool", "Team"])
async def test_created_units(label: str):
    """Every kind of internal unit has a value, which is read from the graph"""
    uid = await create_organization(label, "Exemple", local="U1")
    public_id = await stored_public_id(uid)
    assert is_uuid4(public_id)
    assert (await get_dao(OrganizationBase).get(uid)).public_id == public_id


@pytest.mark.parametrize("operation", ["update", "create_or_update"])
async def test_updated_unit(operation: str):
    """An existing value is kept, a missing one is filled, a received one is ignored"""
    created = _team(public_id=FORGED)
    await get_dao(OrganizationBase).create(created)
    assert is_uuid4(created.public_id) and created.public_id != FORGED

    updated = _team(public_id=FORGED)
    await getattr(get_dao(OrganizationBase), operation)(updated)
    assert updated.public_id == created.public_id == await stored_public_id("local-T1")

    await set_public_id("local-T1", None)
    filled = _team(public_id=FORGED)
    await getattr(get_dao(OrganizationBase), operation)(filled)
    assert is_uuid4(filled.public_id) and filled.public_id != FORGED
    assert filled.public_id == await stored_public_id("local-T1")


async def test_updated_external_unit():
    """The update of an external unit assigns nothing, whatever the received object says"""
    uid = await create_organization("Team", "Équipe", external=True, local="T1")
    updated = _team(public_id=FORGED)
    await get_dao(OrganizationBase).update(updated)
    assert updated.public_id is None
    assert await stored_public_id(uid) is None
