import json

import pytest

from app.amqp.message_mode import MessageMode
from app.config import get_app_settings
from app.models.people import Person
from app.services.people.people_service import PeopleService
from tests.fixtures.person_change_fixtures import HARVEST, IDREF, ORCID, PERSON_UID, \
    build_person, employment, name, name_values, person_data
from tests.fixtures.public_identifier_fixtures import set_public_id
from tests.fixtures.responsibility_fixtures import create_organization

pytestmark = pytest.mark.usefixtures("person_structures")

LOCAL = {"type": "local", "value": "jdoe"}
TIMESTAMP = "2026-01-15T10:00:00.000Z"
UPDATED = ("updated", PERSON_UID, MessageMode.BATCH)
UNCHANGED = ("unchanged", PERSON_UID, MessageMode.BATCH)
BOTH_NAMES = [(["Jane"], ["Doe"]), (["Jeanne"], ["Dupont"])]


async def test_payload_is_complete(test_app, mocked_exchange):
    """
    Given a person with two memberships and two employments
    When an event is sent for this person
    Then its payload holds both memberships and both employments
    """
    await PeopleService().create_person(build_person())
    test_app.amqp_interface.pika_exchanges[
        get_app_settings().amqp_graph_exchange_name] = mocked_exchange
    await PeopleService().signal_person_updated(PERSON_UID)
    mocked_exchange.publish.assert_called_once()
    fields = json.loads(
        mocked_exchange.publish.call_args.kwargs["message"].body.decode())["fields"]
    assert sorted(item["entity_uid"] for item in fields["memberships"]) == ["local-U1", "local-U2"]
    assert sorted((item["entity_uid"], item["position"]["code"])
                  for item in fields["employments"]) == [
               ("local-UNIV1", "MCF"), ("local-UNIV2", "PR")]


async def test_resave_and_confirmation_keep_every_name():
    """
    Given a person with two names
    When the person is read then saved, then one of their identifiers is confirmed
    Then both names are still stored
    """
    service = PeopleService()
    await service.create_person(build_person())
    await service.update_person(await service.get_person(PERSON_UID))
    assert name_values(await service.get_person(PERSON_UID)) == BOTH_NAMES
    await service.confirm_identifier(PERSON_UID, ORCID["type"], ORCID["value"], True,
                                     TIMESTAMP)
    assert name_values(await service.get_person(PERSON_UID)) == BOTH_NAMES


async def _save(sent_signals: list, *people: Person) -> list:
    """Create the first person, update them with the next ones, return the signals of the last"""
    service = PeopleService()
    await service.create_person(people[0])
    for person in people[1:]:
        sent_signals.clear()
        await service.update_person(person)
    return sent_signals


@pytest.mark.parametrize("values", [
    {"memberships": [{"entity_uid": f"local-{unit}"} for unit in ("U1", "U2", "U3")]},
    {"memberships": [{"entity_uid": "local-U1"}, {"entity_uid": "local-U3"}]},
    {"employments": [employment("UNIV1", "MCF")]},
    {"employments": [employment("UNIV1", "PR"), employment("UNIV2", "PR")]},
    {"names": [name("Jane", "Doe"), name("Jeanne", "Durand")]},
    {"display_name": "Jane Dupont"},
    {"display_name_variants": ["J. Doe", "Doe, Jane", "Doe J."]},
], ids=["new-membership", "replaced-membership", "employer", "position", "name", "display-name",
        "variant"])
async def test_change_sends_updated_without_harvest(sent_signals, values: dict):
    """A change of the person, without new identifier, sends one updated event, no harvest"""
    assert await _save(sent_signals, build_person(), build_person(**values)) == [UPDATED]


async def test_external_person_becomes_internal(sent_signals):
    """An external person saved as internal sends an updated event"""
    assert await _save(sent_signals, build_person(external=True), build_person()) == [UPDATED]


async def test_missing_public_id_is_filled(sent_signals):
    """Filling the public identifier sends an updated event, and only once"""
    await _save(sent_signals, build_person())
    await set_public_id(PERSON_UID, None)
    sent_signals.clear()
    await PeopleService().update_person(build_person())
    await PeopleService().update_person(build_person())
    assert sent_signals == [UPDATED, UNCHANGED]


async def test_identifier_confirmed(sent_signals):
    """
    Given a person with an orcid
    When it is confirmed, then received again without its flags
    Then an updated event is sent, then an unchanged one, and both request a harvest
    """
    await _save(sent_signals, build_person())
    sent_signals.clear()
    await PeopleService().confirm_identifier(
        PERSON_UID, ORCID["type"], ORCID["value"], True, TIMESTAMP)
    assert sent_signals == [HARVEST, UPDATED]
    sent_signals.clear()
    await PeopleService().update_person(build_person())
    assert sent_signals == [HARVEST, UNCHANGED]


async def test_new_identifier_requests_a_harvest(sent_signals):
    """An additional identifier sends an updated event and requests a harvest"""
    assert await _save(sent_signals, build_person(), build_person(
        identifiers=[LOCAL, ORCID, IDREF])) == [HARVEST, UPDATED]


async def test_several_changes_send_one_event(sent_signals):
    """Another name, membership and identifier at once send a single person event"""
    assert await _save(sent_signals, build_person(), build_person(
        names=[name("Jane", "Durand")], memberships=[{"entity_uid": "local-U3"}],
        identifiers=[LOCAL, ORCID, IDREF])) == [HARVEST, UPDATED]


@pytest.mark.parametrize("values", [
    {},
    {"memberships": [{"entity_uid": "local-U1", "start_date": "2024-09-01"}],
     "employments": [employment("UNIV1", "MCF", start_date="2024-09-01", end_date="2027-08-31")]},
    {"memberships": [{"entity_uid": "local-U1"}, {"entity_uid": "local-UNKNOWN"}]},
    {"names": [name(" Jane ", "  Doe")]},
    {"employments": [employment("UNIV1", "MCF"), employment("UNIV1")]},
], ids=["same", "dates", "unknown-structure", "spaces", "position"])
async def test_saving_twice_sends_unchanged(sent_signals, values: dict):
    """The second save of the same data sends an unchanged event, and no harvest"""
    # A save of other data first, so that both saves of the data are updates
    first, second = build_person(**values), build_person(**values)
    assert await _save(
        sent_signals, build_person(display_name="Other"), first, second) == [UNCHANGED]


async def test_unknown_structure_is_created_in_between(sent_signals):
    """A membership received before its structure sends updated once the structure exists"""
    values = {"memberships": [{"entity_uid": "local-U4"}]}
    assert await _save(sent_signals, build_person(**values), build_person(**values)) == [UNCHANGED]
    await create_organization("ResearchUnit", "Unité U4", local="U4")
    sent_signals.clear()
    await PeopleService().update_person(build_person(**values))
    assert sent_signals == [UPDATED]


async def test_resave_sends_unchanged(sent_signals):
    """
    Given an internal person with a public identifier
    When the person is read then saved, as the resave commands do
    Then an unchanged event is sent and the stored person is the same
    """
    service = PeopleService()
    await service.create_person(build_person())
    before = await service.get_person(PERSON_UID)
    assert before.public_id
    sent_signals.clear()
    await service.update_person(await service.get_person(PERSON_UID))
    assert sent_signals == [UNCHANGED]
    after = await service.get_person(PERSON_UID)
    assert after.public_id == before.public_id
    assert name_values(after) == name_values(before)
    assert len(after.memberships) == len(after.employments) == len(after.identifiers) == 2


async def test_other_order_sends_unchanged(sent_signals):
    """The same data, each list being in another order, sends an unchanged event"""
    reverse = {key: value[::-1] if isinstance(value, list) else value
               for key, value in person_data().items()}
    assert await _save(sent_signals, build_person(), Person(**reverse)) == [UNCHANGED]
