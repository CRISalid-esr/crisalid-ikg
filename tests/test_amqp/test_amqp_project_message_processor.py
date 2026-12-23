import asyncio
import json

import pytest

from app.amqp.amqp_project_message_processor import AMQPProjectMessageProcessor
from app.config import get_app_settings
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion

ROUTING_KEY = "event.projects.project.{}.batch"


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]


async def _project_node_count() -> int:
    rows = await _run(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding OR n:FundingApplication "
        "RETURN count(n) AS n")
    return rows[0]["n"]


async def _all_node_count() -> int:
    return (await _run("MATCH (n) RETURN count(n) AS n"))[0]["n"]


def _processor() -> AMQPProjectMessageProcessor:
    return AMQPProjectMessageProcessor(asyncio.Queue(), get_app_settings())


async def _process(processor: AMQPProjectMessageProcessor, data: dict) -> None:
    event_type = data["projects_event"]["type"]
    # pylint: disable=protected-access
    await processor._process_message(ROUTING_KEY.format(event_type),
                                     json.dumps(data).encode("utf-8"))


def test_projects_settings():
    """
    Given the test settings
    When the projects settings are read
    Then they hold the defaults of the design
    """
    settings = get_app_settings()
    assert settings.amqp_projects_topic == "projects"
    assert settings.amqp_projects_queue_name == "crisalid-ikg-projects-batch"
    assert settings.amqp_directory_project_event_routing_key == "event.projects.project.*.batch"


@pytest.mark.parametrize("name, event_type", [
    ("created_tides", "created"),
    ("updated_work_packages", "updated"),
    ("updated_aborted_project", "updated"),
    ("unchanged_requested_funding", "unchanged"),
])
async def test_upsert_event_types(project_event_json_data, name, event_type):
    """
    Given a created, updated or unchanged message
    When it is processed
    Then the project is in the graph
    """
    data = project_event_json_data(name)
    assert data["projects_event"]["type"] == event_type
    await _process(_processor(), data)
    uid = data["projects_event"]["data"]["identifiers"][0]["value"]
    rows = await _run("MATCH (p:Project {uid: $uid}) RETURN count(p) AS n", uid=uid)
    assert rows == [{"n": 1}]


async def test_deleted_event(project_event_json_data):
    """
    Given a project written by an unchanged message
    When the deleted message for it is processed, twice
    Then the project is gone, and the second message is accepted
    """
    processor = _processor()
    await _process(processor, project_event_json_data("unchanged_requested_funding"))
    assert await _project_node_count() == 3
    await _process(processor, project_event_json_data("deleted_project"))
    assert await _project_node_count() == 0
    await _process(processor, project_event_json_data("deleted_project"))
    assert await _project_node_count() == 0


@pytest.mark.parametrize("corruption", ["unknown_field", "no_oscar_identifier", "no_envelope"])
async def test_invalid_message_raises_and_leaves_graph_unchanged(project_event_json_data,
                                                                 corruption):
    """
    Given an invalid message
    When it is processed
    Then a ValueError is raised (the message goes to the dead-letter queue) and nothing
    is written
    """
    data = project_event_json_data("created_tides")
    project_data = data["projects_event"]["data"]
    if corruption == "unknown_field":
        project_data["fundings"][0]["application"]["extra"] = True
    elif corruption == "no_oscar_identifier":
        project_data["fundings"][0]["identifiers"] = [{"type": "local", "value": "X"}]
    elif corruption == "no_envelope":
        data = {"structures_event": data["projects_event"]}
    payload = json.dumps(data).encode("utf-8")
    before = await _all_node_count()
    with pytest.raises(ValueError):
        # pylint: disable=protected-access
        await _processor()._process_message(ROUTING_KEY.format("created"), payload)
    assert await _all_node_count() == before


async def test_end_to_end(project_event_json_data, persisted_project_person_ckervella,
                          persisted_project_research_unit_lariv):
    """
    Given the directory person and structure loaded first
    When created_tides, then an update removing a funding, a contribution and changing the
    status, then a deletion are processed
    Then the final graph holds no node of the project and keeps all shared agents
    """
    processor = _processor()
    created = project_event_json_data("created_tides")
    created["projects_event"]["data"]["fundings"].append({
        "identifiers": [{"type": "oscar", "value": "oscar:activity:2099"}],
        "status": "granted",
        "providers": [{"organisation": {
            "entity": "organisation", "name": "Agence Exemple",
            "identifiers": [{"type": "oscar", "value": "oscar:organization:6500"}]},
            "position": "co_funder"}],
        "application": {"identifiers": [{"type": "oscar",
                                         "value": "oscar:activity:2099:application"}],
                        "addressees": [], "requesters": []}})
    await _process(processor, created)
    assert await _project_node_count() == 1 + 4 + 2 + 2
    shared = await _run(
        "MATCH (n) WHERE n:Person OR n:OrganizationUnit OR n:AuthorityOrganization "
        "OR n:SourceOrganization OR n:SourcePerson RETURN elementId(n) AS id ORDER BY id")
    assert len(shared) > 0

    updated = project_event_json_data("created_tides")
    updated["projects_event"]["type"] = "updated"
    updated_data = updated["projects_event"]["data"]
    updated_data["status"] = "aborted"
    updated_data["end_date"] = "2026-06-30"
    updated_data["contributions"] = updated_data["contributions"][:3]
    await _process(processor, updated)
    rows = await _run(
        "MATCH (p:Project {uid: 'oscar:project:1042'}) "
        "RETURN p.status AS status, toString(p.end_date) AS end_date")
    assert rows == [{"status": "aborted", "end_date": "2026-06-30"}]
    assert await _project_node_count() == 1 + 3 + 1 + 1
    assert await _run("MATCH (f:Funding {uid: 'oscar:activity:2099'}) RETURN f") == []

    deleted = project_event_json_data("created_tides")
    deleted["projects_event"]["type"] = "deleted"
    await _process(processor, deleted)
    assert await _project_node_count() == 0
    assert await _run("MATCH (n) WHERE n:ProjectIdentifier OR n:FundingIdentifier "
                      "OPTIONAL MATCH (n)<-[r]-() RETURN count(r) AS n") == [{"n": 0}]
    remaining = await _run(
        "MATCH (n) WHERE n:Person OR n:OrganizationUnit OR n:AuthorityOrganization "
        "OR n:SourceOrganization OR n:SourcePerson RETURN elementId(n) AS id ORDER BY id")
    assert remaining == shared
    assert await _run("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                      uid=persisted_project_person_ckervella.uid) == [{"n": 1}]
    assert await _run("MATCH (o:OrganizationUnit {uid: $uid}) RETURN count(o) AS n",
                      uid=persisted_project_research_unit_lariv.uid) == [{"n": 1}]
