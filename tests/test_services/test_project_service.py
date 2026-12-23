import pytest

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.models.people import Person
from app.models.projects.project_event import ProjectsEventMessage, ProjectsEvent
from app.models.source_organization_identifiers import SourceOrganizationIdentifier
from app.models.source_organizations import SourceOrganization
from app.models.source_people import SourcePerson
from app.services.people.people_service import PeopleService
from app.services.projects.project_service import ProjectService
from app.signals import (project_created, project_updated, project_unchanged, project_deleted,
                         literal_updated)
from tests.fixtures.project_fixtures import MOVED_FUNDING_UID, tides_variant

PROJECT_SIGNALS = {
    "created": project_created,
    "updated": project_updated,
    "unchanged": project_unchanged,
    "deleted": project_deleted,
}


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]


async def _count(query: str, **params) -> int:
    rows = await _run(query, **params)
    return rows[0]["n"]


def _event(data: dict) -> ProjectsEvent:
    return ProjectsEventMessage.model_validate(data).projects_event


def _dao(model):
    return AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_dao(model)


@pytest.fixture(name="project_signals")
def fixture_project_signals():
    """Record the project lifecycle signals as (kind, project_uid) tuples"""
    received = []
    handlers = []

    def _make(kind):
        async def _handler(_sender, **kwargs):
            received.append((kind, kwargs.get("project_uid")))
        return _handler

    for kind, sig in PROJECT_SIGNALS.items():
        handler = _make(kind)
        sig.connect(handler)
        handlers.append((sig, handler))

    async def _literal_handler(sender, **_kwargs):
        # other services (e.g. authority organization location) also send literal_updated
        if isinstance(sender, ProjectService):
            received.append(("literal_updated", None))
    literal_updated.connect(_literal_handler)
    handlers.append((literal_updated, _literal_handler))
    yield received
    for sig, handler in handlers:
        sig.disconnect(handler)


async def _owned_snapshot() -> list[dict]:
    """Every owned project node with its relationships, for write detection"""
    return await _run(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding OR n:FundingApplication "
        "OPTIONAL MATCH (n)-[r]-(m) "
        "RETURN n.uid AS uid, properties(n) AS props, "
        "collect([type(r), elementId(r), m.uid]) AS rels ORDER BY uid")


async def test_signals_can_be_sent():
    """
    Given the project lifecycle signals
    When they are sent
    Then their receivers get the project uid
    """
    received = []

    async def _handler(_sender, **kwargs):
        received.append(kwargs["project_uid"])

    for sig in PROJECT_SIGNALS.values():
        sig.connect(_handler)
        await sig.send_async(None, project_uid="oscar:project:1")
        sig.disconnect(_handler)
    assert received == ["oscar:project:1"] * 4


# Upsert of each example

async def test_created_tides(project_event_json_data, project_signals,
                             persisted_project_person_ckervella,
                             persisted_project_research_unit_lariv):
    """
    Given the directory person and structure of created_tides in the graph
    When the message is processed
    Then the whole subgraph is written and a created signal is sent
    """
    status = await ProjectService().upsert_project(
        _event(project_event_json_data("created_tides")))
    assert status == Neo4jDAO.Status.CREATED
    assert project_signals == [("created", "oscar:project:1042"), ("literal_updated", None)]
    rows = await _run(
        "MATCH (a)-[:HAS_CONTRIBUTION]->(c:ProjectContribution)-[:HAS_TARGET]->"
        "(:Project {uid: 'oscar:project:1042'}) "
        "RETURN c.uid AS uid, labels(a) AS labels, a.uid AS agent ORDER BY uid")
    by_uid = {r["uid"]: r for r in rows}
    assert len(rows) == 4
    assert by_uid["oscar:participation:1042:9311:principal_investigator"]["agent"] == \
           persisted_project_person_ckervella.uid
    assert by_uid["oscar:activityorganization:5521"]["agent"] == \
           persisted_project_research_unit_lariv.uid
    assert "AuthorityOrganization" in by_uid["oscar:activityorganization:5523"]["labels"]
    external = by_uid["oscar:participation:1042:9412:principal_investigator"]
    assert "Person" in external["labels"]
    assert await _count(
        "MATCH (a:AuthorityOrganization)-[:PROVIDES {position: 'funder'}]->"
        "(:Funding {uid: 'oscar:activity:2087'})<-[:REQUESTS]-(app:FundingApplication)"
        "<-[:IS_ADDRESSEE_OF {position: 'funder'}]-(a) RETURN count(*) AS n") == 1
    assert await _count(
        "MATCH ()-[r:IS_REQUESTER_IN]->(:FundingApplication) RETURN count(r) AS n") == 3
    assert await _count(
        "MATCH (p:Project {uid: 'oscar:project:1042'}) WHERE p.message_hash IS NOT NULL "
        "RETURN count(p) AS n") == 1
    assert await _count("MATCH (:Project)-[r]->(:Concept) RETURN count(r) AS n") == 0


async def test_updated_work_packages(project_event_json_data, project_signals):
    """
    Given no project 2001 in the graph
    When an updated message for it is processed
    Then the project is created with its work packages and a created signal is sent
    """
    status = await ProjectService().upsert_project(
        _event(project_event_json_data("updated_work_packages")))
    assert status == Neo4jDAO.Status.CREATED
    assert project_signals[0] == ("created", "oscar:project:2001")
    assert await _count(
        "MATCH (:Person {external: true})-[:HAS_CONTRIBUTION]->(:ProjectContribution)"
        "-[:HAS_TARGET]->(:WorkPackage)-[:IS_PART_OF]->(:Project {uid: 'oscar:project:2001'}) "
        "RETURN count(*) AS n") == 1
    assert await _count("MATCH (w:WorkPackage) RETURN count(w) AS n") == 2


async def test_unchanged_requested_funding(project_event_json_data, project_signals,
                                           persisted_project_person_ckervella):
    """
    Given no project 2002 in the graph
    When an unchanged message for it is processed
    Then the project is written with its requested funding and a created signal is sent
    """
    status = await ProjectService().upsert_project(
        _event(project_event_json_data("unchanged_requested_funding")))
    assert status == Neo4jDAO.Status.CREATED
    assert project_signals[0] == ("created", "oscar:project:2002")
    rows = await _run(
        "MATCH (:Project {uid: 'oscar:project:2002'})-[:FUNDED_BY]->(f:Funding)"
        "<-[:REQUESTS]-(a:FundingApplication) "
        "OPTIONAL MATCH (f)<-[p:PROVIDES]-() "
        "RETURN f.status AS status, f.monetary_amount_value AS amount, a.status AS app, "
        "count(p) AS providers")
    assert rows == [{"status": "requested", "amount": 250000.0, "app": "submitted",
                     "providers": 0}]
    rows = await _run(
        "MATCH (a)-[r:IS_REQUESTER_IN]->(:FundingApplication) "
        "RETURN a.uid AS uid, r.position AS position ORDER BY position")
    assert [r["position"] for r in rows] == ["beneficiary", "principal_investigator"]
    assert rows[1]["uid"] == persisted_project_person_ckervella.uid


async def test_created_for_existing_project(project_event_json_data, project_signals):
    """
    Given project 2003 in the graph
    When a created message for it with a different status is processed
    Then the project is updated, exists once, and an updated signal is sent
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("updated_aborted_project")))
    data = project_event_json_data("updated_aborted_project")
    data["projects_event"]["type"] = "created"
    data["projects_event"]["data"]["status"] = "completed"
    project_signals.clear()
    status = await service.upsert_project(_event(data))
    assert status == Neo4jDAO.Status.UPDATED
    assert project_signals[0] == ("updated", "oscar:project:2003")
    rows = await _run("MATCH (p:Project {uid: 'oscar:project:2003'}) RETURN p.status AS s")
    assert rows == [{"s": "completed"}]


# Skipped agents

async def test_skipped_contributor(project_event_json_data, persisted_project_research_unit_lariv):
    """
    Given a project with a contributor whose login is unknown to the graph
    When it is processed
    Then the project and the other contributions are written, without that contribution,
    and no message hash is stored
    """
    await ProjectService().upsert_project(_event(project_event_json_data("created_tides")))
    rows = await _run("MATCH (c:ProjectContribution) RETURN c.uid AS uid ORDER BY uid")
    assert "oscar:participation:1042:9311:principal_investigator" not in [r["uid"] for r in rows]
    assert len(rows) == 3
    assert await _count("MATCH (f:Funding) RETURN count(f) AS n") == 1
    assert await _count(
        "MATCH (p:Project {uid: 'oscar:project:1042'}) WHERE p.message_hash IS NULL "
        "RETURN count(p) AS n") == 1


async def test_skipped_requester(project_event_json_data, persisted_project_person_ckervella):
    """
    Given an application whose organisation requester has an unknown local identifier
    When it is processed
    Then the funding and application are written, without that requester edge
    """
    data = project_event_json_data("unchanged_requested_funding")
    requester = data["projects_event"]["data"]["fundings"][0]["application"]["requesters"][1]
    requester["agent"]["identifiers"].append({"type": "local", "value": "UNKNOWN"})
    await ProjectService().upsert_project(_event(data))
    assert await _count(
        "MATCH (:Project)-[:FUNDED_BY]->(:Funding)<-[:REQUESTS]-(a:FundingApplication) "
        "RETURN count(a) AS n") == 1
    rows = await _run("MATCH (a)-[:IS_REQUESTER_IN]->(:FundingApplication) RETURN a.uid AS uid")
    assert rows == [{"uid": persisted_project_person_ckervella.uid}]
    assert await _count("MATCH (s:SourceOrganization {uid: 'oscar-oscar:organization:6412'}) "
                        "RETURN count(s) AS n") == 0


# Message hash

@pytest.mark.parametrize("second_type", ["unchanged", "updated", "created"])
async def test_same_message_twice_writes_nothing(project_event_json_data, project_signals,
                                                 persisted_project_person_ckervella,
                                                 persisted_project_research_unit_lariv,
                                                 second_type, monkeypatch):
    """
    Given a message applied with every agent linked
    When a message with the same data is processed, whatever its event type
    Then nothing is written, agents are not resolved, and an unchanged signal is sent
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("created_tides")))
    before = await _owned_snapshot()

    async def _no_resolution(*_args, **_kwargs):
        raise AssertionError("agents must not be resolved again")

    monkeypatch.setattr(
        "app.services.projects.project_agent_resolver.ProjectAgentResolver.resolve_project",
        _no_resolution)
    data = project_event_json_data("created_tides")
    data["projects_event"]["type"] = second_type
    project_signals.clear()
    status = await service.upsert_project(_event(data))
    assert status == Neo4jDAO.Status.UNCHANGED
    assert project_signals == [("unchanged", "oscar:project:1042")]
    assert await _owned_snapshot() == before


async def test_skipped_agent_is_linked_once_it_exists(project_event_json_data, project_signals,
                                                     persisted_project_research_unit_lariv):
    """
    Given a message applied while its principal investigator was not in the graph
    And that person created since
    When an unchanged message with the same data is processed
    Then the contribution of that person is created and the hash is stored
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("created_tides")))
    from tests.fixtures.project_fixtures import \
        PROJECT_PERSON_CKERVELLA_DATA  # pylint: disable=import-outside-toplevel
    await PeopleService().create_person(Person(**PROJECT_PERSON_CKERVELLA_DATA))

    data = project_event_json_data("created_tides")
    data["projects_event"]["type"] = "unchanged"
    project_signals.clear()
    status = await service.upsert_project(_event(data))
    assert status == Neo4jDAO.Status.UPDATED
    assert project_signals[0] == ("updated", "oscar:project:1042")
    assert await _count(
        "MATCH (:Person {external: false})-[:HAS_CONTRIBUTION]->(c:ProjectContribution "
        "{uid: 'oscar:participation:1042:9311:principal_investigator'}) RETURN count(c) AS n") == 1
    assert await _count(
        "MATCH (p:Project {uid: 'oscar:project:1042'}) WHERE p.message_hash IS NOT NULL "
        "RETURN count(p) AS n") == 1


# Deletion

async def test_delete_project(project_event_json_data, project_signals,
                              persisted_project_person_ckervella):
    """
    Given a project in the graph with a funding, an application and a directory person
    When the deleted message is processed, twice
    Then the owned nodes are gone, the person remains, and the second time is a no-op
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("unchanged_requested_funding")))
    event = _event(project_event_json_data("deleted_project"))
    project_signals.clear()
    assert await service.delete_project(event.data.uid) == Neo4jDAO.Status.DELETED
    assert project_signals == [("deleted", "oscar:project:2002")]
    assert await _count(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding OR n:FundingApplication "
        "RETURN count(n) AS n") == 0
    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=persisted_project_person_ckervella.uid) == 1
    assert await _count("MATCH (a:AuthorityOrganization) RETURN count(a) AS n") > 0

    project_signals.clear()
    assert await service.delete_project(event.data.uid) == Neo4jDAO.Status.UNCHANGED
    assert project_signals == [("unchanged", "oscar:project:2002")]


async def test_funder_shared_by_two_projects(project_event_json_data):
    """
    Given two projects whose fundings are provided by the same authority organisation
    When one project is deleted
    Then the organisation still provides the funding of the other one
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("created_tides")))
    await service.upsert_project(_event(project_event_json_data("updated_aborted_project")))
    await service.delete_project("oscar:project:1042")
    assert await _count(
        "MATCH (:AuthorityOrganization)-[:PROVIDES]->(:Funding {uid: 'oscar:activity:3002'}) "
        "RETURN count(*) AS n") == 1


async def test_siret_change_of_organisation_sharing_it_with_a_harvested_one(
        project_event_json_data):
    """
    Given a harvested source organisation holding siret 12345678900011
    And project 1042 written with Oscar organisation 6412 holding the same siret
    When a project message gives organisation 6412 siret 98765432100022 instead
    Then the project is updated, the Oscar source organisation holds only the new siret
    and the harvested one keeps the old siret
    """
    await _dao(SourceOrganization).create(SourceOrganization(
        source="hal", source_identifier="9001", name="Laboratoire Exemple",
        identifiers=[SourceOrganizationIdentifier(type="siret", value="12345678900011")]))
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("created_tides")))

    data = project_event_json_data("created_tides")
    data["projects_event"]["type"] = "updated"
    for identifier in _organisation_identifiers(data, "oscar:organization:6412"):
        if identifier["type"] == "siret":
            identifier["value"] = "98765432100022"
    status = await service.upsert_project(_event(data))

    assert status == Neo4jDAO.Status.UPDATED
    rows = await _run(
        "MATCH (s:SourceOrganization)-[:HAS_IDENTIFIER]->(i {type: 'siret'}) "
        "RETURN s.uid AS uid, collect(i.value) AS sirets ORDER BY uid")
    assert rows == [{"uid": "hal-9001", "sirets": ["12345678900011"]},
                    {"uid": "oscar-oscar:organization:6412", "sirets": ["98765432100022"]}]


def _organisation_identifiers(data: dict, oscar_key: str) -> list[dict]:
    """Identifier lists of every embedded copy of an organisation in a message"""
    found = []

    def _walk(node):
        if isinstance(node, dict):
            identifiers = node.get("identifiers")
            if isinstance(identifiers, list) and {"type": "oscar", "value": oscar_key} in [
                    {"type": i.get("type"), "value": i.get("value")} for i in identifiers]:
                found.append(identifiers)
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for value in node:
                _walk(value)

    _walk(data)
    assert found
    return [identifier for identifiers in found for identifier in identifiers]


async def test_funding_moved_survives_former_project_update(
        project_event_json_data, persisted_project_person_ckervella,
        persisted_project_research_unit_lariv):  # pylint: disable=unused-argument
    """
    Given a funding written with project A, then with project B
    And A updated without the funding
    When B's message is sent again
    Then it is unchanged and the funding is still linked to B
    """
    service = ProjectService()
    tides = project_event_json_data("created_tides")
    project_b = tides_variant(tides, 2102, with_contributions=False)
    await service.upsert_project(_event(tides_variant(tides, 2101)))
    await service.upsert_project(_event(project_b))
    await service.upsert_project(_event(tides_variant(tides, 2101, with_funding=False)))

    status = await service.upsert_project(_event(project_b))

    assert status == Neo4jDAO.Status.UNCHANGED
    rows = await _run(
        "MATCH (p:Project)-[:FUNDED_BY]->(:Funding {uid: $uid})"
        "<-[:REQUESTS]-(:FundingApplication) RETURN p.uid AS uid", uid=MOVED_FUNDING_UID)
    assert rows == [{"uid": "oscar:project:2102"}]


# Re-pointing

async def test_contribution_moves_to_directory_person(project_event_json_data):
    """
    Given a contribution of an external person
    When the contributor gains a login matching a directory person
    Then the contribution is linked from the directory person, and the external person keeps
    no project contribution
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("updated_work_packages")))
    external_uid = (await _run(
        "MATCH (p:Person {external: true}) RETURN p.uid AS uid"))[0]["uid"]
    await PeopleService().create_person(Person(
        display_name="Luca Ferrandi", identifiers=[{"type": "local", "value": "lferrandi"}]))

    data = project_event_json_data("updated_work_packages")
    contributor = data["projects_event"]["data"]["parts"][0]["contributions"][0]["contributor"]
    contributor["identifiers"].append({"type": "local", "value": "lferrandi"})
    await service.upsert_project(_event(data))
    rows = await _run(
        "MATCH (p:Person)-[:HAS_CONTRIBUTION]->(:ProjectContribution "
        "{uid: 'oscar:workpackageperson:77'}) RETURN p.uid AS uid, p.external AS external")
    assert len(rows) == 1 and rows[0]["external"] is False
    assert await _count(
        "MATCH (p:Person {uid: $uid})-[:HAS_CONTRIBUTION]->(:ProjectContribution) "
        "RETURN count(*) AS n", uid=external_uid) == 0


# Regression on queries over :Contribution not anchored on a document

async def _external_person_with_two_contributions(project_event_json_data) -> str:
    """
    Write updated_work_packages (external person Luca Ferrandi, recorded by the oscar source
    person) and give that person a document contribution too.
    :return: uid of the external person
    """
    await ProjectService().upsert_project(_event(project_event_json_data("updated_work_packages")))
    external_uid = (await _run(
        "MATCH (p:Person {external: true}) RETURN p.uid AS uid"))[0]["uid"]
    await _run(
        "MATCH (p:Person {uid: $uid}) "
        "CREATE (d:Document {uid: 'doc-test-1'})-[:HAS_CONTRIBUTION]->"
        "(c:Contribution {roles: ['http://id.loc.gov/vocabulary/relators/aut']}) "
        "CREATE (p)-[:HAS_CONTRIBUTION]->(c)", uid=external_uid)
    return external_uid


async def test_merge_external_people_keeps_both_contributions(project_event_json_data):
    """
    Given an external person with a document and a project contribution
    When it is merged into another external person
    Then both contributions end on the surviving person
    """
    merged_uid = await _external_person_with_two_contributions(project_event_json_data)
    await _dao(Person).create(Person(uid="hal-ferrandi", display_name="L. Ferrandi",
                                     external=True))
    await _dao(Person).merge_people("hal-ferrandi", merged_uid)
    rows = await _run(
        "MATCH (:Person {uid: 'hal-ferrandi'})-[:HAS_CONTRIBUTION]->(c:Contribution) "
        "RETURN c:ProjectContribution AS project ORDER BY project")
    assert rows == [{"project": False}, {"project": True}]
    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=merged_uid) == 0
    assert await _count(
        "MATCH (:ProjectContribution)-[:HAS_TARGET]->(:WorkPackage) RETURN count(*) AS n") == 1


# Project links follow the person on re-link and merge

OSCAR_FERRANDI = "oscar-oscar:person:9412"
HAL_FERRANDI = "hal-lferrandi"
WORK_PACKAGE_CONTRIBUTION = "oscar:workpackageperson:77"
TIDES_CONTRIBUTION = "oscar:participation:1042:9412:principal_investigator"
TIDES_APPLICATION = "oscar:activity:2087:application"


async def _internal_person(local: str, **identifiers: str) -> str:
    """Create a directory person with a login and optional other identifiers"""
    ids = [{"type": "local", "value": local}] + [
        {"type": key, "value": value} for key, value in identifiers.items()]
    await PeopleService().create_person(Person(display_name="Luca Ferrandi", identifiers=ids))
    return (await _run(
        "MATCH (p:Person {external: false})-[:HAS_IDENTIFIER]->({type: 'local', value: $local}) "
        "RETURN p.uid AS uid", local=local))[0]["uid"]


async def _also_recorded_by_hal(person_uid: str) -> None:
    """Give a person a second source person, from HAL"""
    await _dao(SourcePerson).create(SourcePerson(
        source="hal", source_identifier="lferrandi", name="Luca Ferrandi"))
    await _dao(SourcePerson).link_to_person([HAL_FERRANDI], person_uid)


async def _contributors(contribution_uid: str) -> list[str]:
    rows = await _run(
        "MATCH (p:Person)-[:HAS_CONTRIBUTION]->(:ProjectContribution {uid: $uid}) "
        "RETURN p.uid AS uid", uid=contribution_uid)
    return [row["uid"] for row in rows]


async def _requester_positions(person_uid: str) -> list[str]:
    rows = await _run(
        "MATCH (:Person {uid: $uid})-[r:IS_REQUESTER_IN]->(:FundingApplication {uid: $app}) "
        "RETURN r.position AS position", uid=person_uid, app=TIDES_APPLICATION)
    return [row["position"] for row in rows]


async def _document_contributions(person_uid: str) -> int:
    return await _count(
        "MATCH (:Person {uid: $uid})-[:HAS_CONTRIBUTION]->(c:Contribution) "
        "WHERE NOT c:ProjectContribution RETURN count(c) AS n", uid=person_uid)


async def test_relink_oscar_source_person_moves_project_links(project_event_json_data):
    """
    Given an external person recorded by a HAL and an Oscar source person,
    with a document and a project contribution
    When the Oscar source person is linked to another person
    Then the project contribution starts from the new person, and the external person
    is kept with its document contribution
    """
    external_uid = await _external_person_with_two_contributions(project_event_json_data)
    await _also_recorded_by_hal(external_uid)
    internal_uid = await _internal_person("lferrandi")

    await _dao(SourcePerson).link_to_person([OSCAR_FERRANDI], internal_uid)

    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [internal_uid]
    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=external_uid) == 1
    assert await _document_contributions(external_uid) == 1


async def test_relink_hal_source_person_keeps_project_links(project_event_json_data):
    """
    Given an external person recorded by a HAL and an Oscar source person,
    with a document and a project contribution
    When the HAL source person is linked to another person
    Then the external person keeps its project contribution
    """
    external_uid = await _external_person_with_two_contributions(project_event_json_data)
    await _also_recorded_by_hal(external_uid)
    internal_uid = await _internal_person("lferrandi")

    await _dao(SourcePerson).link_to_person([HAL_FERRANDI], internal_uid)

    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [external_uid]


async def test_relink_keeps_contribution_to_project_not_processed(
        project_event_json_data, persisted_project_person_ckervella,
        persisted_project_research_unit_lariv):  # pylint: disable=unused-argument
    """
    Given an external person recorded only by Oscar, contributing to projects A and B
    When its source person is linked to a directory person while project A is processed
    Then the contribution to project B starts from the directory person,
    and project B sent again is unchanged and keeps that contribution
    """
    service = ProjectService()
    await service.upsert_project(_event(project_event_json_data("updated_work_packages")))
    await service.upsert_project(_event(project_event_json_data("created_tides")))
    internal_uid = await _internal_person("lferrandi", orcid="0000-0002-1825-0097")

    data = project_event_json_data("updated_work_packages")
    contributor = data["projects_event"]["data"]["parts"][0]["contributions"][0]["contributor"]
    contributor["identifiers"].append({"type": "orcid", "value": "0000-0002-1825-0097"})
    await service.upsert_project(_event(data))
    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [internal_uid]

    assert await _contributors(TIDES_CONTRIBUTION) == [internal_uid]
    status = await service.upsert_project(_event(project_event_json_data("created_tides")))
    assert status == Neo4jDAO.Status.UNCHANGED
    assert await _contributors(TIDES_CONTRIBUTION) == [internal_uid]


async def _tides_with_external_requester(project_event_json_data) -> str:
    """Write created_tides; return the external person resolved for oscar:person:9412"""
    await ProjectService().upsert_project(_event(project_event_json_data("created_tides")))
    return (await _run(
        "MATCH (p:Person {external: true})-[:RECORDED_BY]->(:SourcePerson {uid: $sp}) "
        "RETURN p.uid AS uid", sp=OSCAR_FERRANDI))[0]["uid"]


async def _add_requester_link(person_uid: str, position: str) -> None:
    await _run(
        "MATCH (p:Person {uid: $uid}), (a:FundingApplication {uid: $app}) "
        "CREATE (p)-[:IS_REQUESTER_IN {position: $position}]->(a)",
        uid=person_uid, app=TIDES_APPLICATION, position=position)


@pytest.mark.parametrize("already_requester", [False, True])
async def test_relink_moves_requester_link(project_event_json_data, already_requester):
    """
    Given an external person recorded only by Oscar, principal investigator requester
    of an application
    When its source person is linked to another person, already requester of that
    application with the same position or not
    Then the new person is requester of the application once, as principal investigator
    """
    external_uid = await _tides_with_external_requester(project_event_json_data)
    internal_uid = await _internal_person("lferrandi")
    if already_requester:
        await _add_requester_link(internal_uid, "principal_investigator")

    await _dao(SourcePerson).link_to_person([OSCAR_FERRANDI], internal_uid)

    assert await _requester_positions(internal_uid) == ["principal_investigator"]
    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=external_uid) == 0


async def test_relink_several_source_people_of_the_same_person(project_event_json_data):
    """
    Given an external person recorded by a HAL and an Oscar source person,
    with a document and a project contribution
    When both source people are linked to another person in one call
    Then the project contribution starts from the new person, and the external person
    is removed with its document contribution
    """
    external_uid = await _external_person_with_two_contributions(project_event_json_data)
    await _also_recorded_by_hal(external_uid)
    internal_uid = await _internal_person("lferrandi")

    await _dao(SourcePerson).link_to_person([OSCAR_FERRANDI, HAL_FERRANDI], internal_uid)

    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [internal_uid]
    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=external_uid) == 0
    assert await _count("MATCH (c:Contribution) WHERE NOT c:ProjectContribution "
                        "RETURN count(c) AS n") == 0


async def test_relink_to_missing_person_deletes_nothing(project_event_json_data):
    """
    Given an external person recorded only by Oscar, with a document and a project contribution
    When its source person is linked to a person uid that does not exist
    Then nothing is deleted or moved
    """
    external_uid = await _external_person_with_two_contributions(project_event_json_data)

    await _dao(SourcePerson).link_to_person([OSCAR_FERRANDI], "missing-person")

    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [external_uid]
    assert await _document_contributions(external_uid) == 1
    assert await _count(
        "MATCH (:Person {uid: $uid})-[:RECORDED_BY]->(:SourcePerson {uid: $sp}) "
        "RETURN count(*) AS n", uid=external_uid, sp=OSCAR_FERRANDI) == 1


@pytest.mark.parametrize("already_requester", [False, True])
async def test_merge_external_people_moves_requester_link(project_event_json_data,
                                                          already_requester):
    """
    Given an external person, principal investigator requester of an application
    When it is merged into another external person, already requester of that application
    with the same position or not
    Then the surviving person is requester of the application once, as principal investigator
    """
    merged_uid = await _tides_with_external_requester(project_event_json_data)
    await _dao(Person).create(Person(uid="hal-ferrandi", display_name="L. Ferrandi",
                                     external=True))
    if already_requester:
        await _add_requester_link("hal-ferrandi", "principal_investigator")

    await _dao(Person).merge_people("hal-ferrandi", merged_uid)

    assert await _requester_positions("hal-ferrandi") == ["principal_investigator"]


async def test_unlink_last_source_person_moves_project_contribution(project_event_json_data):
    """
    Given an external person recorded only by the oscar source person, with a document and a
    project contribution
    When that source person is linked to another person
    Then the external person is removed with its document contribution, and the project
    contribution starts from the new person without a new project message
    """
    external_uid = await _external_person_with_two_contributions(project_event_json_data)
    internal_uid = await _internal_person("lferrandi")

    await _dao(SourcePerson).link_to_person([OSCAR_FERRANDI], internal_uid)

    assert await _count("MATCH (p:Person {uid: $uid}) RETURN count(p) AS n",
                        uid=external_uid) == 0
    assert await _count("MATCH (c:Contribution) WHERE NOT c:ProjectContribution "
                        "RETURN count(c) AS n") == 0
    assert await _count("MATCH (d:Document {uid: 'doc-test-1'}) RETURN count(d) AS n") == 1
    assert await _contributors(WORK_PACKAGE_CONTRIBUTION) == [internal_uid]
