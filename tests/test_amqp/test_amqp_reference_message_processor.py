import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.amqp.amqp_reference_message_processor import AMQReferenceMessageProcessor
from app.config import get_app_settings
from app.models.source_records import SourceRecord
from app.signals import source_record_created, source_record_updated

_ROUTING_KEY = "event.references.reference.event.batch"
_HAL_ARTICLE_A_FILE = (Path(__file__).resolve().parents[1] / "data" / "source_records"
                       / "hal_article_a_source_record.json")


def _hal_article_a_reference_data() -> dict:
    # read from file: the json data fixture is mutated when the persisted fixture is built
    with open(_HAL_ARTICLE_A_FILE, encoding="utf-8") as file:
        return json.load(file)


def _reference_payload(reference_data: dict, event_type: str, enhanced: bool,
                       force_recompute: bool | None) -> bytes:
    harvesting = {
        "identifier_used_type": "orcid",
        "identifier_used_value": "0000-0001-2345-6789",
    }
    if force_recompute is not None:
        harvesting["force_recompute"] = force_recompute
    payload = {
        "reference_event": {
            "type": event_type,
            "enhanced": enhanced,
            "reference": reference_data,
        },
        "entity": {
            "name": "John Doe",
            "identifiers": [
                {"type": "local", "value": "jdoe@univ-domain.edu"},
                {"type": "orcid", "value": "0000-0001-2345-6789"},
            ],
        },
        "harvesting": harvesting,
    }
    return json.dumps(payload).encode("utf-8")


def _processor() -> AMQReferenceMessageProcessor:
    return AMQReferenceMessageProcessor(asyncio.Queue(), get_app_settings())


@pytest.mark.parametrize(
    "event_type, enhanced, force_recompute, expected_path",
    [
        ("created", False, None, "create"),
        ("created", False, True, "create"),
        ("updated", False, None, "update"),
        ("updated", False, True, "update"),
        ("unchanged", True, None, "update"),
        ("unchanged", True, False, "update"),
        ("unchanged", True, True, "update"),
        ("unchanged", False, None, "skip"),
        ("unchanged", False, False, "skip"),
        ("unchanged", False, True, "update"),
    ],
)
async def test_reference_event_routing_with_force_recompute(
        event_type: str,
        enhanced: bool,
        force_recompute: bool | None,
        expected_path: str,
):
    """
    Given a reference event with a type, an enhanced flag and an optional force_recompute flag
    When the reference message processor handles it
    Then it is routed to the create path, the update path or skipped
    """
    processor = _processor()
    payload = _reference_payload(_hal_article_a_reference_data(), event_type,
                                 enhanced, force_recompute)
    with patch.object(processor, "_create_source_record", new_callable=AsyncMock) as create, \
            patch.object(processor, "_update_source_record", new_callable=AsyncMock) as update:
        # pylint: disable=protected-access
        await processor._process_message(_ROUTING_KEY, payload)
    assert create.await_count == (1 if expected_path == "create" else 0)
    assert update.await_count == (1 if expected_path == "update" else 0)


async def test_unchanged_reference_with_force_recompute_emits_source_record_updated(
        hal_article_a_source_record_persisted_model: SourceRecord,
):
    """
    Given an existing source record
    When an unchanged, non-enhanced reference event with force_recompute=true is received
    Then the source record goes through the update path and source_record_updated is emitted
    """
    updated_ids = []

    async def on_updated(_, **kwargs):
        updated_ids.append(kwargs["source_record_id"])

    payload = _reference_payload(_hal_article_a_reference_data(), "unchanged",
                                 False, True)
    with source_record_updated.connected_to(on_updated):
        # pylint: disable=protected-access
        await _processor()._process_message(_ROUTING_KEY, payload)
    assert updated_ids == [hal_article_a_source_record_persisted_model.uid]


async def test_unchanged_reference_without_force_recompute_is_skipped(
        hal_article_a_source_record_persisted_model: SourceRecord,  # pylint: disable=unused-argument
):
    """
    Given an existing source record
    When an unchanged, non-enhanced reference event without force_recompute is received
    Then no source record signal is emitted
    """
    emitted = []

    async def on_signal(_, **kwargs):
        emitted.append(kwargs["source_record_id"])

    payload = _reference_payload(_hal_article_a_reference_data(), "unchanged",
                                 False, None)
    with source_record_updated.connected_to(on_signal), \
            source_record_created.connected_to(on_signal):
        # pylint: disable=protected-access
        await _processor()._process_message(_ROUTING_KEY, payload)
    assert not emitted
