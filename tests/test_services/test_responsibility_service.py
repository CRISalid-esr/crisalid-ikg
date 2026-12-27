from datetime import date
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest

from app.amqp.message_mode import MessageMode
from app.errors.not_found_error import NotFoundError
from app.errors.responsibility_error import ResponsibilityEventError, ResponsibilityRefusedError
from app.models.lookups.agent_reference import AgentReference
from app.models.literal import Literal
from app.models.memberships import Membership
from app.models.people import Person
from app.models.lookups.responsibility_criteria import ResponsibilityCriteria
from app.models.responsibilities import ResponsibilityUpdate
from app.services.organizations.organization_unit_service import OrganizationUnitService
from app.services.people.people_service import PeopleService
from app.services.responsibilities.responsibility_service import ResponsibilityService
from app.signals import person_updated, structure_updated
from tests.fixtures.responsibility_fixtures import create_organization, create_person, \
    create_responsibility, get_dao, run_query

pytestmark = pytest.mark.usefixtures("responsibility_positions")

SNAPSHOT = """
MATCH (r:Responsibility)
OPTIONAL MATCH (r)-[rel]-(other)
WITH r, rel, other ORDER BY elementId(rel)
RETURN elementId(r) AS id, properties(r) AS properties,
       collect([elementId(rel), type(rel), elementId(other)]) AS relationships
ORDER BY id
"""


@pytest.fixture(name="signals")
def fixture_signals():
    """Signals sent for persons and structures, as (kind, uid, mode)"""
    received = []

    async def on_person(_, payload, mode):
        received.append(("person", payload, mode))

    async def on_structure(_, payload, mode):
        received.append(("structure", payload, mode))

    with person_updated.connected_to(on_person), structure_updated.connected_to(on_structure):
        yield received


def _expected_signals(person_uid: str, organization_uid: str) -> list:
    return [("person", person_uid, MessageMode.INTERACTIVE),
            ("structure", organization_uid, MessageMode.INTERACTIVE)]


async def _assert_refused(signals: list, error_type: type, *reasons: str, **values) -> None:
    """Check that a creation is refused, that nothing is written and no signal is sent"""
    with pytest.raises(error_type) as error:
        await create_responsibility(**values)
    for reason in reasons:
        assert reason in str(error.value)
    assert await run_query("MATCH (r:Responsibility) RETURN r") == []
    assert not signals


async def test_create(signals, director_uid, unit_uid):
    """A responsibility gets a UUID, and both ends are signalled as interactive"""
    created = await create_responsibility(director_uid, unit_uid, "D30", start="2025-01-01")
    assert str(UUID(created.uid)) == created.uid
    assert created.source == "cli"
    assert created.person.uid == director_uid
    assert created.organization.uid == unit_uid
    assert signals == _expected_signals(director_uid, unit_uid)


async def test_external_person_is_refused(signals, unit_uid):
    """An external co-author cannot hold a responsibility"""
    uid = await create_person("ext", "Alex Smith", external=True)
    await _assert_refused(signals, ResponsibilityRefusedError, uid, "external",
                          person_uid=uid, organization_uid=unit_uid, position_code="D30")


async def test_missing_person_is_refused(signals, unit_uid):
    """The person must exist"""
    await _assert_refused(signals, NotFoundError, "local-unknown",
                          person_uid="local-unknown", organization_uid=unit_uid,
                          position_code="D30")


async def test_external_institution_is_refused(signals, director_uid, external_university_uid):
    """An external institution cannot be a target"""
    await _assert_refused(signals, ResponsibilityRefusedError, "external",
                          person_uid=director_uid, organization_uid=external_university_uid,
                          position_code="P00")


async def test_missing_organization_is_refused(signals, director_uid):
    """The organisation must exist"""
    await _assert_refused(signals, NotFoundError, "local-unknown",
                          person_uid=director_uid, organization_uid="local-unknown",
                          position_code="D30")


async def test_position_that_does_not_apply_is_refused(signals, director_uid):
    """There is no president of a team"""
    team_uid = await create_organization("Team", "Équipe Exemple", local="T1")
    await _assert_refused(signals, ResponsibilityRefusedError, "P00", "team",
                          person_uid=director_uid, organization_uid=team_uid,
                          position_code="P00")


async def test_unknown_position_is_refused(signals, director_uid, university_uid):
    """The position must exist in the graph"""
    await _assert_refused(signals, NotFoundError, "P10/UNKNOWN",
                          person_uid=director_uid, organization_uid=university_uid,
                          position_code="P10/UNKNOWN")


async def test_dates_in_the_wrong_order_are_refused(signals, director_uid, unit_uid):
    """The start cannot be after the end"""
    await _assert_refused(signals, ResponsibilityRefusedError, "2025-09-01", "2025-08-31",
                          person_uid=director_uid, organization_uid=unit_uid,
                          position_code="D30", start="2025-09-01", end="2025-08-31")


async def test_two_labels_in_one_language_are_refused(signals, director_uid, unit_uid):
    """There is at most one label per language"""
    await _assert_refused(signals, ResponsibilityRefusedError, "one label per language",
                          person_uid=director_uid, organization_uid=unit_uid,
                          position_code="D30",
                          labels=[Literal(value="Un", language="fr"),
                                  Literal(value="Deux", language="fr")])


async def test_accepted_targets(director_uid, university_uid):
    """An internal institution has a president, a doctoral school a director"""
    school_uid = await create_organization("DoctoralSchool", "ED Exemple", local="ED1")
    president = await create_responsibility(director_uid, university_uid, "P00")
    director = await create_responsibility(director_uid, school_uid, "D30")
    assert president.organization.uid == university_uid
    assert director.organization.uid == school_uid


async def test_two_directors_at_once(director_uid, unit_uid):
    """No rule limits the number of holders of a position"""
    other_uid = await create_person("asmith", "Alex Smith")
    for uid in (director_uid, other_uid):
        await create_responsibility(uid, unit_uid, "D30", start="2025-01-01")
    found = await ResponsibilityService().search(
        ResponsibilityCriteria(organization_uid=unit_uid, at=date(2025, 6, 1)))
    assert {item.person.uid for item in found} == {director_uid, other_uid}


@pytest.mark.usefixtures("external_university_uid")
async def test_identifier_shared_with_an_external_node(director_uid, university_uid):
    """An identifier designates the internal node only"""
    await create_person("ext", "Jane Doe", external=True, orcid="0000-0001-2345-6789")
    created = await ResponsibilityService().create(
        person=AgentReference.from_identifier("orcid:0000-0001-2345-6789"),
        organization=AgentReference.from_identifier("uai:0123456X"),
        position_code="P00", source="cli")
    assert created.person.uid == director_uid
    assert created.organization.uid == university_uid


async def test_ambiguous_identifier():
    """An identifier shared by two internal organisations is an error naming both"""
    uids = [await create_organization("ResearchUnit", "Unité", local=local, nns="200012345X")
            for local in ("U1", "U2")]
    with pytest.raises(ResponsibilityRefusedError) as error:
        await ResponsibilityService().resolve_organization(
            AgentReference.from_identifier("nns:200012345X"))
    assert all(uid in str(error.value) for uid in uids)


@pytest.mark.usefixtures("external_university_uid")
@pytest.mark.parametrize("identifier, error_type, reason", [
    ("uai:0123456X", ResponsibilityRefusedError, "external"),
    ("uai:9999999Z", NotFoundError, "uai:9999999Z"),
    ("foo:1", ResponsibilityRefusedError, "foo"),
])
async def test_identifier_without_internal_match(identifier, error_type, reason):
    """An identifier matching no internal organisation is an error giving the reason"""
    with pytest.raises(error_type, match=reason):
        await ResponsibilityService().resolve_organization(
            AgentReference.from_identifier(identifier))


async def test_end_of_a_mandate(signals, director_uid, unit_uid):
    """Setting the end date changes nothing else, and signals both ends"""
    before = await create_responsibility(director_uid, unit_uid, "D30", start="2025-01-01",
                                         labels=[Literal(value="Un", language="fr")])
    signals.clear()
    after = await ResponsibilityService().update(
        before.uid, ResponsibilityUpdate(end_date=date(2026, 8, 31)))
    assert after.end_date == date(2026, 8, 31)
    assert after.updated_at > before.updated_at
    unchanged = {"end_date", "updated_at"}
    assert after.model_dump(exclude=unchanged) == before.model_dump(exclude=unchanged)
    assert signals == _expected_signals(director_uid, unit_uid)


async def test_update_labels_and_dates(director_uid, unit_uid):
    """Labels are replaced or removed by language, and dates can be removed"""
    service = ResponsibilityService()
    created = await create_responsibility(
        director_uid, unit_uid, "H40", start="2025-01-01", end="2025-12-31",
        labels=[Literal(value="Un", language="fr"), Literal(value="One", language="en")])
    updated = await service.update(created.uid, ResponsibilityUpdate(
        labels=[Literal(value="Deux", language="fr")], start_date=None))
    assert {label.language: label.value for label in updated.labels} == {
        "fr": "Deux", "en": "One"}
    assert (updated.start_date, updated.end_date) == (None, date(2025, 12, 31))
    updated = await service.update(created.uid, ResponsibilityUpdate(
        removed_label_languages=["fr"], position_code="J60"))
    assert [label.value for label in updated.labels] == ["One"]
    assert updated.position.code == "J60"


@pytest.mark.parametrize("changes", [
    {"end_date": date(2025, 8, 31)},
    {"position_code": "P00"},
    {"position_code": "D30/UNKNOWN"},
    {"position_code": ""},
    {"removed_label_languages": ["en"]},
    {"removed_label_languages": ["fr"], "labels": [Literal(value="A", language="fr")]},
])
async def test_refused_update(signals, director_uid, unit_uid, changes):
    """A refused update leaves the responsibility unchanged and sends no signal"""
    created = await create_responsibility(director_uid, unit_uid, "D30", start="2025-09-01",
                                          labels=[Literal(value="Un", language="fr")])
    signals.clear()
    before = await run_query(SNAPSHOT)
    with pytest.raises(ValueError):
        await ResponsibilityService().update(created.uid, ResponsibilityUpdate(**changes))
    assert await run_query(SNAPSHOT) == before
    assert not signals


async def test_delete(signals, director_uid, unit_uid):
    """A deletion signals both ends"""
    created = await create_responsibility(director_uid, unit_uid, "D30")
    signals.clear()
    await ResponsibilityService().delete(created.uid)
    assert await run_query("MATCH (r:Responsibility) RETURN r") == []
    assert signals == _expected_signals(director_uid, unit_uid)


async def test_unknown_responsibility(signals):
    """Reading, updating or deleting an unknown responsibility is an error"""
    service = ResponsibilityService()
    for operation in (service.get("unknown"), service.delete("unknown"),
                      service.update("unknown", ResponsibilityUpdate(position_code="D30"))):
        with pytest.raises(NotFoundError, match="responsibility unknown is not found"):
            await operation
    assert not signals


async def test_failure_to_send_an_event(signals, director_uid, unit_uid):
    """
    Given an event that cannot be sent for the person
    Then the responsibility exists, the other event is sent, and the error says what to do
    """
    with patch.object(PeopleService, "signal_person_updated",
                      AsyncMock(side_effect=ConnectionError("down"))):
        with pytest.raises(ResponsibilityEventError) as error:
            await create_responsibility(director_uid, unit_uid, "D30")
    rows = await run_query("MATCH (r:Responsibility) RETURN r.uid AS uid")
    assert rows[0]["uid"] in str(error.value)
    assert f"people dispatch-event updated {director_uid}" in str(error.value)
    assert "structures dispatch-event" not in str(error.value)
    assert signals == [("structure", unit_uid, MessageMode.INTERACTIVE)]


async def test_signals_are_batch_by_default(signals):
    """Other callers of the signal methods still send batch messages"""
    await PeopleService().signal_person_updated("local-a")
    await OrganizationUnitService().signal_structure_updated("local-b")
    assert signals == [("person", "local-a", MessageMode.BATCH),
                       ("structure", "local-b", MessageMode.BATCH)]


async def test_person_and_structure_messages_leave_responsibilities(director_uid, unit_uid):
    """
    Given a responsibility
    When its person and its organisation are updated and resaved
    Then its node and relationships are the same
    """
    await create_responsibility(director_uid, unit_uid, "D30", start="2025-01-01",
                                labels=[Literal(value="Un", language="fr")])
    before = await run_query(SNAPSHOT)

    people_service = PeopleService()
    person = await people_service.get_person(director_uid)
    person.memberships = [Membership(entity_uid=unit_uid)]
    person.display_name = "Jane Doe-Smith"
    await people_service.update_person(person)
    await people_service.create_or_update_person(person)
    await people_service.update_person(await people_service.get_person(director_uid))
    assert (await people_service.get_person(director_uid)).memberships

    structure_service = OrganizationUnitService()
    structure = await structure_service.get_structure_by_uid(unit_uid)
    structure.long_labels = [Literal(value="Nouveau nom", language="fr")]
    await structure_service.update_structure(structure)
    await structure_service.create_or_update_structure(structure)

    assert await run_query(SNAPSHOT) == before


async def test_merge_of_external_people(director_uid, unit_uid):
    """Merging external persons does not touch responsibilities"""
    await create_responsibility(director_uid, unit_uid, "D30")
    before = await run_query(SNAPSHOT)
    kept = await create_person("ext1", "Alex Smith", external=True)
    merged = await create_person("ext2", "A. Smith", external=True)
    await get_dao(Person).merge_people(kept, merged)
    assert await run_query("MATCH (p:Person {uid: $uid}) RETURN p", uid=merged) == []
    assert await run_query(SNAPSHOT) == before
