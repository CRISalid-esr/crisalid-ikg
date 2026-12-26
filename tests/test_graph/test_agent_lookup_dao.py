import pytest

from app.models.identifier_types import OrganizationIdentifierType, PersonIdentifierType
from app.models.organization_unit import OrganizationBase
from app.models.people import Person
from tests.fixtures.responsibility_fixtures import create_person, get_dao


async def test_every_organization_with_an_identifier(university_uid, external_university_uid):
    """An identifier shared by an internal and an external institution gives both"""
    found = await get_dao(OrganizationBase).find_all_by_identifier(
        OrganizationIdentifierType.UAI, "0123456X")
    assert {(unit.uid, unit.external, unit.type) for unit in found} == {
        (university_uid, False, "Institution"), (external_university_uid, True, "Institution")}


async def test_every_person_with_an_identifier(director_uid):
    """An identifier shared by an internal and an external person gives both"""
    external_uid = await create_person(
        "ext", "Jane Doe", external=True, orcid="0000-0001-2345-6789")
    found = await get_dao(Person).find_all_by_identifier(
        PersonIdentifierType.ORCID, "0000-0001-2345-6789")
    assert {(person.uid, person.external) for person in found} == {
        (director_uid, False), (external_uid, True)}
    internal = next(person for person in found if not person.external)
    assert {(item.type, item.value) for item in internal.identifiers} == {
        ("local", "jdoe"), ("orcid", "0000-0001-2345-6789")}


@pytest.mark.parametrize("name", [
    "O'Neil (Anne-Marie)", "a && b || !c", 'x:"y"~2 [1 TO 2] {a} ^3 \\ / * ?', "AND", "OR NOT",
    "-", "+ -", "&&", "<b>", "=",
])
async def test_special_characters_in_a_name(name):
    """No name makes the full-text query fail"""
    assert await get_dao(Person).find_internal_by_name(name) == []


@pytest.mark.parametrize("name, found", [
    ("O'Neil (Anne-Marie)", True), ("neil", False), ("anne-marie", True),
    ("ANNE-MARIE O'NEIL", True), ("Anne-Marie Smith", False),
])
async def test_all_words_must_match(name, found):
    """Words match in any order, ignoring case, and all of them are required"""
    uid = await create_person("amoneil", "Anne-Marie O'Neil")
    people = await get_dao(Person).find_internal_by_name(name)
    assert [person.uid for person in people] == ([uid] if found else [])
