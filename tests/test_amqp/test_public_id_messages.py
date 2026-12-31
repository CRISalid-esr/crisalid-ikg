import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from app.amqp.amqp_people_message_processor import AMQPPeopleMessageProcessor
from app.amqp.amqp_structure_message_processor import AMQPStructureMessageProcessor
from app.config import get_app_settings
from app.services.organizations.organization_unit_service import OrganizationUnitService
from app.services.people.people_service import PeopleService
from tests.fixtures.public_identifier_fixtures import FORGED, is_uuid4, stored_public_id
from tests.fixtures.responsibility_fixtures import create_organization, create_person, run_query


@pytest.fixture(name="published_fields")
def fixture_published_fields(test_app, mocked_exchange):
    """Function returning the fields of the only message published"""
    test_app.amqp_interface.pika_exchanges[
        get_app_settings().amqp_graph_exchange_name] = mocked_exchange

    def _fields() -> dict:
        mocked_exchange.publish.assert_called_once()
        return json.loads(
            mocked_exchange.publish.call_args.kwargs["message"].body.decode())["fields"]

    return _fields


@pytest.mark.parametrize("event", ["updated", "deleted"])
@pytest.mark.parametrize("external", [False, True])
async def test_person_events(published_fields, event: str, external: bool):
    """The key is always there, null for external persons even if the node has a value"""
    uid = await create_person("jdoe", "Jane Doe")
    if external:
        await run_query("MATCH (p:Person {uid: $uid}) SET p.external = true", uid=uid)
    await getattr(PeopleService(), f"signal_person_{event}")(uid)
    expected = None if external else await stored_public_id(uid)
    assert published_fields()["public_id"] == expected
    assert external or is_uuid4(expected)


@pytest.mark.parametrize("event", ["updated", "deleted"])
@pytest.mark.parametrize("external", [False, True])
async def test_structure_events(published_fields, event: str, external: bool):
    """The key is always there, null for external units"""
    uid = await create_organization(
        "Institution", "Université Exemple", external=external, uai="0123456X")
    await getattr(OrganizationUnitService(), f"signal_structure_{event}")(uid)
    fields = published_fields()
    assert "public_id" in fields and "external" not in fields
    assert fields["public_id"] == await stored_public_id(uid)
    assert is_uuid4(fields["public_id"]) is not external


@pytest.mark.parametrize("event", ["created", "updated", "unchanged"])
async def test_forged_value_in_person_message(event: str):
    """The received value is ignored, whether the person exists or not"""
    processor = AMQPPeopleMessageProcessor(asyncio.Queue(), get_app_settings())
    message = json.dumps({"people_event": {"type": event, "data": {
        "display_name": "Jane Doe", "public_id": FORGED,
        "identifiers": [{"type": "local", "value": "jdoe"}]}}}).encode("utf-8")
    values = set()
    with patch.object(PeopleService, "signal_publications_to_be_updated", AsyncMock()):
        for _ in range(2):
            await processor._process_message("", message)  # pylint: disable=protected-access
            values.add(await stored_public_id("local-jdoe"))
    assert len(values) == 1
    assert is_uuid4(value := values.pop()) and value != FORGED


async def test_external_person_described_by_the_directory():
    """An external person becomes internal through a 'created' message, and gets a value"""
    uid = "orcid-0000-0002-1825-0097"
    await run_query("CREATE (:Person {uid: $uid, display_name: 'J', external: true})", uid=uid)
    processor = AMQPPeopleMessageProcessor(asyncio.Queue(), get_app_settings())
    message = json.dumps({"people_event": {"type": "created", "data": {
        "display_name": "Jane Doe",
        "identifiers": [{"type": "orcid", "value": "0000-0002-1825-0097"}]}}}).encode("utf-8")
    await processor._process_message("", message)  # pylint: disable=protected-access
    rows = await run_query("MATCH (p:Person) RETURN p.uid AS uid, p.external AS external")
    assert rows == [{"uid": uid, "external": False}]
    assert is_uuid4(await stored_public_id(uid))


@pytest.mark.parametrize("event", ["created", "updated", "unchanged"])
async def test_forged_value_in_structure_message(event: str):
    """The received value is ignored, whether the structure exists or not"""
    processor = AMQPStructureMessageProcessor(asyncio.Queue(), get_app_settings())
    message = json.dumps({"structures_event": {"type": event, "data": {
        "generic_type": "team", "public_id": FORGED,
        "long_labels": [{"value": "Équipe", "language": "fr"}],
        "identifiers": [{"type": "local", "value": "T1"}]}}}).encode("utf-8")
    values = set()
    for _ in range(2):
        await processor._process_message("", message)  # pylint: disable=protected-access
        values.add(await stored_public_id("local-T1"))
    assert len(values) == 1
    assert is_uuid4(value := values.pop()) and value != FORGED
