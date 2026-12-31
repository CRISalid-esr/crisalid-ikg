import asyncio

import pytest

from app.errors.not_found_error import NotFoundError
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.person_dao import PersonDAO
from app.models.people import Person
from tests.fixtures.person_change_fixtures import IDREF, ORCID, PERSON_UID, build_person, \
    employment, employment_values, membership_uids, name, person_data
from tests.fixtures.public_identifier_fixtures import set_public_id
from tests.fixtures.responsibility_fixtures import get_dao, run_query

pytestmark = pytest.mark.usefixtures("person_structures")

LOCAL = {"type": "local", "value": "jdoe"}


async def _create_then_update(**values) -> PersonDAO.UpdateStatus:
    """Create the default person, update it with other values and return the status"""
    await get_dao(Person).create(build_person())
    return await _update(**values)


async def _update(**values) -> PersonDAO.UpdateStatus:
    return (await get_dao(Person).update(build_person(**values)))[2]


@pytest.mark.parametrize("values, identifiers_changed", [
    ({"display_name": "Jane Dupont"}, False),
    ({"display_name_variants": ["J. Doe"]}, False),
    ({"names": [name("Jane", "Doe")]}, False),
    ({"names": [name("Jane", "Doe"), name("Jeanne", "Durand")]}, False),
    ({"identifiers": [LOCAL, ORCID, IDREF]}, True),
    ({"identifiers": [LOCAL]}, True),
    ({"identifiers": [LOCAL, ORCID | {"validated": True}]}, True),
    ({"memberships": [{"entity_uid": "local-U1"}, {"entity_uid": "local-U3"}]}, False),
    ({"memberships": []}, False),
    ({"employments": [employment("UNIV1", "MCF")]}, False),
    ({"employments": [employment("UNIV1", "PR"), employment("UNIV2", "PR")]}, False),
    ({"employments": [employment("UNIV1"), employment("UNIV2", "PR")]}, False),
    ({"external": True}, False),
])
async def test_each_compared_field(values: dict, identifiers_changed: bool):
    """A change of any stored field changes the person, only identifiers change identifiers"""
    assert await _create_then_update(**values) == (True, identifiers_changed)
    assert (await _update(**values)).person_changed is False


async def test_missing_public_id_is_a_change():
    """Filling the public identifier changes the person"""
    await get_dao(Person).create(build_person())
    await set_public_id(PERSON_UID, None)
    assert await _update() == (True, False)
    assert await _update() == (False, False)


async def test_order_is_not_a_change():
    """The same values in another order, at every level, change nothing"""
    two_first_names = {"first_names": [{"value": "Jane", "language": "fr"},
                                       {"value": "Ann", "language": "en"}],
                       "last_names": [{"value": "Doe", "language": "fr"},
                                      {"value": "Roe", "language": "en"}]}
    data = person_data(names=[two_first_names, name("Jeanne", "Dupont")])
    await get_dao(Person).create(Person(**data))
    reverse = {key: value[::-1] if isinstance(value, list) else value
               for key, value in data.items()}
    reverse["names"] = [{key: value[::-1] for key, value in item.items()}
                        for item in reverse["names"]]
    _, _, status = await get_dao(Person).update(Person(**reverse))
    assert status == (False, False)


async def test_two_employments_in_one_institution():
    """One employment has a position, the other has none: both are stored"""
    employments = [employment("UNIV1", "MCF"), employment("UNIV1")]
    assert (await _create_then_update(employments=employments)).person_changed
    person = await get_dao(Person).get(PERSON_UID)
    assert employment_values(person) == [("local-UNIV1", ""), ("local-UNIV1", "MCF")]
    assert await _update(employments=employments[::-1]) == (False, False)


async def test_values_not_stored_cause_no_rewrite():
    """
    Given a person whose edges are marked
    When the person is updated with dates and position titles
    Then the edges are still the same ones
    """
    await get_dao(Person).create(build_person())
    await run_query("MATCH (:Person)-[r:MEMBER_OF|EMPLOYED_AT]->() SET r.marked = true")
    dates = {"start_date": "2024-09-01", "end_date": "2026-08-31"}
    data = person_data(
        memberships=[{"entity_uid": f"local-{unit}"} | dates for unit in ("U1", "U2")],
        employments=[employment("UNIV1", "MCF", **dates), employment("UNIV2", "PR", **dates)])
    person = Person(**data)
    assert all(item.position.title for item in person.employments)
    assert (await get_dao(Person).update(person))[2] == (False, False)
    rows = await run_query("MATCH (:Person)-[r:MEMBER_OF|EMPLOYED_AT]->() "
                           "RETURN count(r) AS total, count(r.marked) AS marked")
    assert rows == [{"total": 4, "marked": 4}]


async def test_update_of_missing_person():
    """Locking a missing person creates nothing"""
    with pytest.raises(NotFoundError):
        await get_dao(Person).update(build_person())
    assert await run_query("MATCH (p:Person) RETURN p") == []


async def test_lock_leaves_no_property():
    """The property written to lock a person is not stored"""
    await _create_then_update()
    rows = await run_query("MATCH (p:Person) RETURN keys(p) AS keys")
    assert set(rows[0]["keys"]) == {
        "uid", "public_id", "display_name", "display_name_variants", "external"}


async def _wait_for_blocked_transaction() -> None:
    for _ in range(100):
        rows = await run_query("SHOW TRANSACTIONS YIELD status RETURN collect(status) AS all")
        if any(status.startswith("Blocked") for status in rows[0]["all"]):
            return
        await asyncio.sleep(0.05)
    pytest.fail("The second update did not wait for the first one")


@pytest.mark.parametrize("values", [
    {"display_name": "Jane Dupont"},
    {"memberships": [{"entity_uid": "local-U3"}]},
], ids=["display-name", "membership"])
async def test_overlapping_updates_both_see_their_change(values: dict):
    """
    Given an update that has changed a person and is not committed
    When another update starts, and writes back the former data after it
    Then both report a change, and the former data is stored
    """
    dao = get_dao(Person)
    await dao.create(build_person())
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            async with await session.begin_transaction() as tx:
                # pylint: disable-next=protected-access
                first = await dao._update_person_transaction(
                    tx, build_person(**values))
                second_update = asyncio.create_task(dao.update(build_person()))
                await _wait_for_blocked_transaction()
                await tx.commit()
    _, _, second = await second_update
    assert first == (True, False)
    assert second == (True, False)
    person = await dao.get(PERSON_UID)
    assert person.display_name == "Jane Doe"
    assert membership_uids(person) == ["local-U1", "local-U2"]
