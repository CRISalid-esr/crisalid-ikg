import pytest

from app.models.people import Person
from tests.fixtures.person_change_fixtures import PERSON_UID, build_person, employment_values, \
    membership_uids, name, name_values, orphan_names_count
from tests.fixtures.responsibility_fixtures import get_dao, run_query


@pytest.mark.usefixtures("person_structures")
async def test_get_returns_every_value_once():
    """
    Given a person with two names, two memberships and two employments
    When the person is read by uid
    Then each of them is returned exactly once
    """
    await get_dao(Person).create(build_person())
    person = await get_dao(Person).get(PERSON_UID)
    assert name_values(person) == [(["Jane"], ["Doe"]), (["Jeanne"], ["Dupont"])]
    assert membership_uids(person) == ["local-U1", "local-U2"]
    assert employment_values(person) == [("local-UNIV1", "MCF"), ("local-UNIV2", "PR")]
    assert sorted(item.type.value for item in person.identifiers) == ["local", "orcid"]


@pytest.mark.usefixtures("person_structures")
@pytest.mark.parametrize("missing", ["names", "identifiers", "memberships", "employments"])
async def test_get_person_without_some_values(missing: str):
    """
    Given a person without names, identifiers, memberships or employments
    When the person is read by uid
    Then the list is empty and the others are complete
    """
    await get_dao(Person).create(build_person(uid=PERSON_UID, **{missing: []}))
    person = await get_dao(Person).get(PERSON_UID)
    assert {key: len(getattr(person, key))
            for key in ("names", "identifiers", "memberships", "employments")} == {
        "names": 2, "identifiers": 2, "memberships": 2, "employments": 2} | {missing: 0}


async def test_get_bare_and_missing_person():
    """A node without any relation is read, and a missing person gives None"""
    await run_query("CREATE (:Person {uid: $uid, display_name: 'J'})", uid=PERSON_UID)
    person = await get_dao(Person).get(PERSON_UID)
    assert (person.uid, person.display_name, person.external) == (PERSON_UID, "J", False)
    assert not (person.names or person.identifiers or person.memberships or person.employments)
    assert await get_dao(Person).get("local-nobody") is None


@pytest.mark.parametrize("partial, expected", [
    (name("Jane", None), (["Jane"], [])),
    (name(None, "Doe"), ([], ["Doe"])),
])
async def test_update_keeps_partial_names(partial: dict, expected: tuple):
    """
    Given an existing person
    When the person is updated with a complete name and a partial one
    Then both are stored, and no name is left without person
    """
    values = {"memberships": [], "employments": []}
    await get_dao(Person).create(build_person(**values))
    await get_dao(Person).update(
        build_person(names=[partial, name("Jeanne", "Dupont")], **values))
    person = await get_dao(Person).get(PERSON_UID)
    assert name_values(person) == sorted([expected, (["Jeanne"], ["Dupont"])])
    assert await orphan_names_count() == 0
