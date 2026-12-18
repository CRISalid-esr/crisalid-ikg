import asyncio
import json

from app.amqp.amqp_structure_message_processor import AMQPStructureMessageProcessor
from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.models.organization_unit import OrganizationBase


async def test_structure_message_carries_hal_collection(
        test_app,  # pylint: disable=unused-argument
        research_unit_a_json_data: dict,
):
    """
    A created then updated structure message with hal_collection
    stores and overwrites the value in the graph.
    """
    processor = AMQPStructureMessageProcessor(asyncio.Queue(), get_app_settings())
    dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(OrganizationBase)

    created = {"structures_event": {
        "type": "created",
        "data": {**research_unit_a_json_data, "hal_collection": "https://hal.science/A"},
    }}
    # pylint: disable=protected-access
    await processor._process_message("event.structures.structure.created",
                                     json.dumps(created).encode("utf-8"))
    retrieved = await dao.get("local-U123")
    assert retrieved.hal_collection == "https://hal.science/A"

    updated = {"structures_event": {
        "type": "updated",
        "data": {**research_unit_a_json_data, "hal_collection": "https://hal.science/B"},
    }}
    await processor._process_message("event.structures.structure.updated",
                                     json.dumps(updated).encode("utf-8"))
    retrieved = await dao.get("local-U123")
    assert retrieved.hal_collection == "https://hal.science/B"


def _structure_message(event_type: str, json_data: dict, uris: list) -> bytes:
    contacts = [
        *json_data.get("contacts", []),
        *[{"type": "electronical_address", "format": "website_address", "value": {"uri": uri}}
          for uri in uris],
    ]
    return json.dumps({"structures_event": {
        "type": event_type,
        "data": {**json_data, "contacts": contacts},
    }}).encode("utf-8")


async def test_structure_message_carries_website_address(
        test_app,  # pylint: disable=unused-argument
        research_unit_a_json_data: dict,
):
    """
    A created then updated structure message with a website_address contact
    stores and overwrites the value in the graph; an update without one keeps it.
    """
    processor = AMQPStructureMessageProcessor(asyncio.Queue(), get_app_settings())
    dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(OrganizationBase)

    # pylint: disable=protected-access
    await processor._process_message(
        "event.structures.structure.created",
        _structure_message("created", research_unit_a_json_data, ["https://a.org"]))
    retrieved = await dao.get("local-U123")
    assert [ea.uri for ea in retrieved.electronical_addresses] == ["https://a.org"]

    await processor._process_message(
        "event.structures.structure.updated",
        _structure_message("updated", research_unit_a_json_data, ["https://b.org"]))
    retrieved = await dao.get("local-U123")
    assert [ea.uri for ea in retrieved.electronical_addresses] == ["https://b.org"]

    await processor._process_message(
        "event.structures.structure.updated",
        _structure_message("updated", research_unit_a_json_data, []))
    retrieved = await dao.get("local-U123")
    assert [ea.uri for ea in retrieved.electronical_addresses] == ["https://b.org"]
