import asyncio
import json

import pytest

from app.amqp.amqp_people_message_processor import AMQPPeopleMessageProcessor
from app.amqp.message_mode import MessageMode
from app.config import get_app_settings
from tests.fixtures.person_change_fixtures import HARVEST, IDREF, ORCID, PERSON_UID, person_data

pytestmark = pytest.mark.usefixtures("person_structures")

UPDATED = ("updated", PERSON_UID, MessageMode.BATCH)
UNCHANGED = ("unchanged", PERSON_UID, MessageMode.BATCH)
NEW_IDENTIFIER = {"identifiers": [{"type": "local", "value": "jdoe"}, ORCID, IDREF]}


async def _process(event_type: str, **values) -> None:
    processor = AMQPPeopleMessageProcessor(asyncio.Queue(), get_app_settings())
    message = json.dumps({"people_event": {"type": event_type, "data": person_data(**values)}})
    await processor._process_message("", message.encode("utf-8"))  # pylint: disable=protected-access


@pytest.mark.parametrize("values, expected", [
    ({}, UNCHANGED),
    ({"memberships": [{"entity_uid": "local-U1"}, {"entity_uid": "local-U3"}]}, UPDATED),
    (NEW_IDENTIFIER, UPDATED),
], ids=["same", "membership", "identifier"])
async def test_message_of_type_unchanged(sent_signals, values: dict, expected: tuple):
    """
    Given an existing person
    When a directory message of type unchanged is processed
    Then one event is sent, whose action tells if the person changed, and never a harvest
    """
    await _process("created")
    sent_signals.clear()
    await _process("unchanged", **values)
    assert sent_signals == [expected]


async def test_message_of_type_updated(sent_signals):
    """The same new identifier requests a harvest with a message of type updated"""
    await _process("created")
    sent_signals.clear()
    await _process("updated", **NEW_IDENTIFIER)
    assert sent_signals == [HARVEST, UPDATED]
