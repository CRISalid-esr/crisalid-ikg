import json

import pytest

from app.config import get_app_settings
from app.models.literal import Literal
from app.services.people.people_service import PeopleService
from app.services.organizations.organization_unit_service import OrganizationUnitService
from app.services.responsibilities.responsibility_service import ResponsibilityService
from tests.fixtures.responsibility_fixtures import create_person, create_responsibility

pytestmark = pytest.mark.usefixtures("responsibility_positions")


@pytest.fixture(name="published")
def fixture_published(test_app, mocked_exchange):
    """Function returning the messages published since the last call, by routing key"""
    test_app.amqp_interface.pika_exchanges[
        get_app_settings().amqp_graph_exchange_name] = mocked_exchange

    def _published() -> dict[str, dict]:
        messages = {
            call.kwargs["routing_key"]: json.loads(call.kwargs["message"].body.decode())
            for call in mocked_exchange.publish.call_args_list}
        mocked_exchange.publish.reset_mock()
        return messages

    return _published


async def test_person_with_former_and_current_responsibilities(
        published, director_uid, unit_uid, university_uid):
    """Person events have all responsibilities, with the uid of the organisation"""
    former = await create_responsibility(
        director_uid, unit_uid, "D30", start="2015-01-01", end="2019-12-31",
        labels=[Literal(value="Direction par intérim", language="fr")])
    current = await create_responsibility(
        director_uid, university_uid, "P10/VP_RECHERCHE", start="2025-01-01")
    published()
    await PeopleService().signal_person_unchanged(director_uid)
    fields = published()["event.people.person.unchanged.batch"]["fields"]
    assert sorted(fields["responsibilities"], key=lambda item: item["start_date"]) == [
        {
            "uid": former.uid,
            "start_date": "2015-01-01",
            "end_date": "2019-12-31",
            "source": "cli",
            "position": {
                "code": "D30",
                "generic_code": "D30",
                "local_code": None,
                "category": "organizational",
                "labels": [{"value": label.value, "language": label.language}
                           for label in former.position.labels],
            },
            "labels": [{"value": "Direction par intérim", "language": "fr"}],
            "organization_uid": unit_uid,
        },
        {
            "uid": current.uid,
            "start_date": "2025-01-01",
            "end_date": None,
            "source": "cli",
            "position": {
                "code": "P10/VP_RECHERCHE",
                "generic_code": "P10",
                "local_code": "VP_RECHERCHE",
                "category": "organizational",
                "labels": [{"value": "Vice-président/Vice-présidente Recherche", "language": "fr"}],
            },
            "labels": [],
            "organization_uid": university_uid,
        },
    ]


async def test_person_without_responsibility(published, director_uid):
    """The list is empty, and the other fields are those of before"""
    await PeopleService().signal_person_created(director_uid)
    fields = published()["event.people.person.created.batch"]["fields"]
    assert fields["responsibilities"] == []
    assert set(fields) == {
        "display_name", "first_name", "last_name", "external", "uid", "public_id",
        "identifiers", "memberships", "employments", "responsibilities"}


async def test_structure_only_has_its_own_responsibilities(
        published, director_uid, unit_uid, university_uid):
    """Structure events have the responsibilities on this structure, with the person's uid"""
    president_uid = await create_person("asmith", "Alex Smith")
    director = await create_responsibility(director_uid, unit_uid, "D30")
    await create_responsibility(president_uid, university_uid, "P00")
    published()
    await OrganizationUnitService().signal_structure_created(unit_uid)
    fields = published()["event.structures.structure.created.batch"]["fields"]
    assert [(item["uid"], item["person_uid"]) for item in fields["responsibilities"]] == [
        (director.uid, director_uid)]
    assert "organization_uid" not in fields["responsibilities"][0]


async def test_changes_publish_the_state_after_them(published, director_uid, unit_uid):
    """Creation and deletion publish interactive events of both ends"""
    person_key = "event.people.person.updated.interactive"
    structure_key = "event.structures.structure.updated.interactive"

    created = await create_responsibility(director_uid, unit_uid, "D30")
    messages = published()
    assert set(messages) == {person_key, structure_key}
    for message in messages.values():
        assert message["event"] == "updated"
        assert [item["uid"] for item in message["fields"]["responsibilities"]] == [created.uid]

    await ResponsibilityService().delete(created.uid)
    messages = published()
    assert set(messages) == {person_key, structure_key}
    for message in messages.values():
        assert message["fields"]["responsibilities"] == []
