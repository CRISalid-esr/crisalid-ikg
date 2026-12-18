"""
End-to-end identifier ownership flows through the real AMQP processors: directory people
events (cdb) and SoVisu+ user actions, with no service mocked.
"""
import asyncio
import json

import pytest

from app.amqp.amqp_people_message_processor import AMQPPeopleMessageProcessor
from app.amqp.amqp_user_actions_message_processor import AMQPUserActionsMessageProcessor
from app.config import get_app_settings
from app.models.identifier_types import PersonIdentifierType
from app.signals import person_identifiers_updated, publications_to_be_updated
from tests.identifier_graph_helpers import person_links_of_type, node_holders, \
    assert_identifier_invariants, recorded_signals

ORCID = PersonIdentifierType.ORCID.value
LOCAL_X = "x@univ-domain.edu"
LOCAL_Y = "y@univ-domain.edu"
ORCID_A = "0000-0001-1111-1111"
ORCID_B = "0000-0002-2222-2222"
TIMESTAMP = "2025-08-26T06:17:28.243Z"


async def _directory_event(local: str, orcids: list[str], event_type: str = "updated") -> None:
    """Process a directory people event (no flags on identifiers)."""
    payload = {"people_event": {"type": event_type, "data": {
        "names": [{"last_names": [{"value": local.split("@", maxsplit=1)[0], "language": "fr"}],
                   "first_names": [{"value": "Test", "language": "fr"}]}],
        "identifiers": [{"type": "local", "value": local},
                        *[{"type": ORCID, "value": orcid} for orcid in orcids]],
        "memberships": [],
        "employments": [],
    }}}
    processor = AMQPPeopleMessageProcessor(asyncio.Queue(), get_app_settings())
    # pylint: disable=protected-access
    await processor._process_message("event.people.person.*",
                                     json.dumps(payload).encode("utf-8"))


async def _user_action(local: str, action_type: str, value: str,
                       authenticated: bool = False) -> None:
    """Process a SoVisu+ identifier user action."""
    if action_type == "REMOVE":
        parameters = {"type": ORCID, "value": value}
    else:
        parameters = {"identifier": {"type": ORCID, "value": value,
                                     "authenticated": authenticated}}
    payload = {
        "actionType": action_type,
        "targetType": "PERSON",
        "targetUid": f"local-{local}",
        "path": "identifiers",
        "parameters": parameters,
        "timestamp": TIMESTAMP,
        "personUid": f"local-{local}",
        "application": "sovisuplus",
    }
    processor = AMQPUserActionsMessageProcessor(asyncio.Queue(), get_app_settings())
    # pylint: disable=protected-access
    await processor._process_message("task.people.person.*",
                                     json.dumps(payload).encode("utf-8"))


async def _orcid_state(local: str) -> list[tuple]:
    return [(link["value"], link["canceled"], link["validated"], link["authenticated"])
            for link in await person_links_of_type(f"local-{local}", ORCID)]


@pytest.mark.asyncio
async def test_removed_identifier_survives_directory_reloads(
        test_app,  # pylint: disable=unused-argument
):
    """
    Given a person created by the directory with orcid A
    When SoVisu+ removes A and the directory keeps sending A
    Then A stays canceled and no identifier update / harvest is triggered by the reloads
    """
    await _directory_event(LOCAL_X, [ORCID_A], event_type="created")
    await _user_action(LOCAL_X, "REMOVE", ORCID_A)

    with recorded_signals(person_identifiers_updated, publications_to_be_updated) as records:
        await _directory_event(LOCAL_X, [ORCID_A], event_type="unchanged")
        await _directory_event(LOCAL_X, [ORCID_A], event_type="updated")

    assert await _orcid_state(LOCAL_X) == [(ORCID_A, True, False, False)]
    assert records[person_identifiers_updated.name] == []
    assert records[publications_to_be_updated.name] == []
    await assert_identifier_invariants()


@pytest.mark.asyncio
async def test_sovisu_replacement_survives_directory_reloads(
        test_app,  # pylint: disable=unused-argument
):
    """
    Given a person created by the directory with orcid A
    When SoVisu+ replaces it by an authenticated orcid B (REMOVE + ADD)
    and the directory keeps sending A
    Then the person keeps B only, authenticated
    """
    await _directory_event(LOCAL_X, [ORCID_A], event_type="created")
    await _user_action(LOCAL_X, "REMOVE", ORCID_A)
    with recorded_signals(publications_to_be_updated) as records:
        await _user_action(LOCAL_X, "ADD", ORCID_B, authenticated=True)
    assert records[publications_to_be_updated.name][0]["payload"]["force_recompute"] is True

    await _directory_event(LOCAL_X, [ORCID_A], event_type="unchanged")
    await _directory_event(LOCAL_X, [ORCID_A], event_type="updated")

    assert await _orcid_state(LOCAL_X) == [(ORCID_B, False, True, True)]
    assert await node_holders(ORCID, ORCID_A) == []
    await assert_identifier_invariants()


@pytest.mark.asyncio
async def test_canceled_value_moved_to_another_person_then_new_value_from_directory(
        test_app,  # pylint: disable=unused-argument
):
    """
    Given X removed orcid A in SoVisu+, and Y then got A from the directory and confirmed it
    When the directory sends a new orcid B for X
    Then X's canceled relationship is re-pointed to B, and Y keeps A with its flags
    """
    await _directory_event(LOCAL_X, [ORCID_A], event_type="created")
    await _user_action(LOCAL_X, "REMOVE", ORCID_A)
    await _directory_event(LOCAL_Y, [ORCID_A], event_type="created")
    await _user_action(LOCAL_Y, "UPDATE", ORCID_A)
    assert await _orcid_state(LOCAL_Y) == [(ORCID_A, False, True, False)]

    await _directory_event(LOCAL_X, [ORCID_B])

    assert await _orcid_state(LOCAL_X) == [(ORCID_B, False, False, False)]
    assert await _orcid_state(LOCAL_Y) == [(ORCID_A, False, True, False)]
    await assert_identifier_invariants()


@pytest.mark.asyncio
async def test_sovisu_cannot_take_value_active_on_another_internal_person(
        test_app,  # pylint: disable=unused-argument
):
    """
    Given orcid A active on internal person Y
    When SoVisu+ adds A for X
    Then the action fails and nothing changes
    """
    await _directory_event(LOCAL_Y, [ORCID_A], event_type="created")
    await _directory_event(LOCAL_X, [], event_type="created")

    with pytest.raises(ValueError):
        await _user_action(LOCAL_X, "ADD", ORCID_A)

    assert await _orcid_state(LOCAL_X) == []
    assert await _orcid_state(LOCAL_Y) == [(ORCID_A, False, False, False)]
