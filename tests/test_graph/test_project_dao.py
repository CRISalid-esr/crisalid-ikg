import pytest

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.project_dao import ProjectDAO
from app.models.projects.project_agents import ResolvedAgent, ProjectAgentLabel
from app.models.projects.project_event import ProjectsEventMessage, ProjectNodeMessage
from tests.fixtures.project_fixtures import MOVED_FUNDING_UID, OTHER_FUNDING_UID, tides_variant

PERSON = ProjectAgentLabel.PERSON
ORGANIZATION_UNIT = ProjectAgentLabel.ORGANIZATION_UNIT
AUTHORITY = ProjectAgentLabel.AUTHORITY_ORGANIZATION


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]


def _dao() -> ProjectDAO:
    factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
    return factory.get_dao(ProjectNodeMessage)


def _project(data: dict) -> ProjectNodeMessage:
    return ProjectsEventMessage.model_validate(data).projects_event.data


@pytest.fixture(name="shared_agents")
async def fixture_shared_agents() -> dict[str, ResolvedAgent]:
    """
    Agents of the created_tides example, created directly in the graph:
    an internal and an external person, an organization unit and two authority organizations
    """
    await _run(
        "CREATE (:Person {uid: 'test-ckervella', external: false}) "
        "CREATE (:Person {uid: 'test-lferrandi', external: true}) "
        "CREATE (:OrganizationUnit:Unit:ResearchUnit {uid: 'test-U990'}) "
        "CREATE (:AuthorityOrganization:AuthorityOrganizationState {uid: 'test-univ'}) "
        "CREATE (:AuthorityOrganization:AuthorityOrganizationRoot {uid: 'test-fondation'})")
    return {
        "oscar:person:9311": ResolvedAgent(uid="test-ckervella", label=PERSON),
        "oscar:person:9412": ResolvedAgent(uid="test-lferrandi", label=PERSON),
        "oscar:organization:6410": ResolvedAgent(uid="test-U990", label=ORGANIZATION_UNIT),
        "oscar:organization:6412": ResolvedAgent(uid="test-univ", label=AUTHORITY),
        "oscar:organization:6415": ResolvedAgent(uid="test-fondation", label=AUTHORITY),
    }


def test_factory_returns_project_dao():
    """
    Given the Neo4j DAO factory
    When a DAO is requested for the project model
    Then a ProjectDAO is returned
    """
    assert isinstance(_dao(), ProjectDAO)


async def test_write_project_with_work_packages(project_event_json_data, shared_agents):
    """
    Given the updated_work_packages example
    When it is written
    Then the project and its work packages are nested, labelled, with names and identifiers,
    and absent optional fields are not set
    """
    project = _project(project_event_json_data("updated_work_packages"))
    status = await _dao().write_project(project, shared_agents)
    assert status == Neo4jDAO.Status.CREATED

    rows = await _run(
        "MATCH (wp:Project:WorkPackage)-[:IS_PART_OF]->(p:Project {uid: 'oscar:project:2001'}) "
        "RETURN wp.uid AS uid, wp.code AS code, labels(wp) AS labels ORDER BY uid")
    assert [r["uid"] for r in rows] == ["oscar:workpackage:31", "oscar:workpackage:32"]
    assert [r["code"] for r in rows] == ["WP1", "WP2"]
    assert all("Task" not in r["labels"] for r in rows)

    rows = await _run(
        "MATCH (p:Project {uid: 'oscar:project:2001'}) "
        "OPTIONAL MATCH (p)-[:HAS_NAME]->(n:Literal) "
        "OPTIONAL MATCH (p)-[:HAS_IDENTIFIER]->(i:ProjectIdentifier) "
        "RETURN p AS project, labels(p) AS labels, collect(DISTINCT n) AS names, "
        "collect(DISTINCT i) AS identifiers")
    project_node = rows[0]["project"]
    assert rows[0]["labels"] == ["Project"]
    assert project_node["acronym"] == "SYNWP"
    assert project_node["status"] == "awaiting_start"
    assert "end_date" not in project_node
    assert "start_date" not in project_node
    assert "code" not in project_node
    assert rows[0]["names"] == [{
        "value": "Synthetic project with work packages", "language": "und",
        "type": "project_name", "embedding_status": "pending"}]
    assert rows[0]["identifiers"] == [{"type": "oscar", "value": "oscar:project:2001"}]

    rows = await _run(
        "MATCH (:Person {uid: 'test-lferrandi'})-[:HAS_CONTRIBUTION]->"
        "(c:Contribution:ProjectContribution)-[:HAS_TARGET]->(t:Project) "
        "RETURN c.uid AS uid, c.role AS role, t.uid AS target")
    assert rows == [{"uid": "oscar:workpackageperson:77", "role": "project_member",
                     "target": "oscar:workpackage:31"}]


async def test_task_nested_in_work_package(project_event_json_data, shared_agents):
    """
    Given a project with a work package holding a task
    When it is written
    Then Task -IS_PART_OF-> WorkPackage -IS_PART_OF-> Project
    """
    data = project_event_json_data("updated_work_packages")
    work_package = data["projects_event"]["data"]["parts"][0]
    work_package["parts"] = [{
        "identifiers": [{"type": "oscar", "value": "oscar:task:1"}],
        "kind": "task", "names": [{"value": "Sampling", "language": "en"}],
        "subjects": [], "parts": [], "contributions": [], "fundings": []}]
    await _dao().write_project(_project(data), shared_agents)
    rows = await _run(
        "MATCH (:Project:Task {uid: 'oscar:task:1'})-[:IS_PART_OF]->"
        "(:Project:WorkPackage {uid: 'oscar:workpackage:31'})-[:IS_PART_OF]->"
        "(p:Project {uid: 'oscar:project:2001'}) RETURN count(*) AS n")
    assert rows[0]["n"] == 1


async def test_descriptions(project_event_json_data, shared_agents):
    """
    Given a project with generated descriptions in two languages, and the same text as
    public and internal description
    When it is written
    Then descriptions are text literals with the kind on the edge, and the shared text is
    one node with two edges
    """
    data = project_event_json_data("created_tides")
    project_data = data["projects_event"]["data"]
    project_data["internal_description"] = list(project_data["public_description"])
    await _dao().write_project(_project(data), shared_agents)
    rows = await _run(
        "MATCH (:Project {uid: 'oscar:project:1042'})-[r:HAS_DESCRIPTION]->(t:TextLiteral) "
        "RETURN r.type AS kind, t.language AS language, elementId(t) AS id, "
        "t.type AS type, t:Embeddable AS embeddable ORDER BY kind, language")
    assert [(r["kind"], r["language"]) for r in rows] == [
        ("generated", "en"), ("generated", "fr"), ("internal", "en"), ("public", "en")]
    assert all(r["type"] == "project_description" and r["embeddable"] for r in rows)
    assert rows[2]["id"] == rows[3]["id"]


async def test_contributions(project_event_json_data, shared_agents):
    """
    Given the created_tides example
    When it is written
    Then person and organisation contributions are linked from their agents,
    and contributions recorded on a funding are associated to it
    """
    await _dao().write_project(_project(project_event_json_data("created_tides")), shared_agents)
    rows = await _run(
        "MATCH (a)-[:HAS_CONTRIBUTION]->(c:Contribution:ProjectContribution)"
        "-[:HAS_TARGET]->(:Project {uid: 'oscar:project:1042'}) "
        "OPTIONAL MATCH (c)-[:ASSOCIATED_TO]->(f:Funding) "
        "RETURN a.uid AS agent, c.uid AS uid, c.role AS role, c.start_date AS start, "
        "f.uid AS funding ORDER BY uid")
    by_uid = {r["uid"]: r for r in rows}
    assert len(rows) == 4
    pi = by_uid["oscar:participation:1042:9311:principal_investigator"]
    assert pi["agent"] == "test-ckervella"
    assert pi["role"] == "principal_investigator"
    assert pi["start"].iso_format() == "2026-01-01"
    assert pi["funding"] is None
    host = by_uid["oscar:activityorganization:5521"]
    assert host["agent"] == "test-U990"
    assert host["role"] == "host_structure"
    assert host["funding"] == "oscar:activity:2087"
    assert by_uid["oscar:activityorganization:5523"]["agent"] == "test-univ"


async def test_fundings_and_applications(project_event_json_data, shared_agents):
    """
    Given the created_tides example
    When it is written
    Then the funding is linked to the project, with a numeric amount, its identifiers,
    no name, its provider, and its application with requesters and addressee
    """
    await _dao().write_project(_project(project_event_json_data("created_tides")), shared_agents)
    rows = await _run(
        "MATCH (:Project {uid: 'oscar:project:1042'})-[:FUNDED_BY]->(f:Funding) "
        "OPTIONAL MATCH (f)-[:HAS_IDENTIFIER]->(i:FundingIdentifier) "
        "RETURN f AS funding, collect(i.type + '=' + i.value) AS identifiers")
    assert len(rows) == 1
    funding = rows[0]["funding"]
    assert funding["uid"] == "oscar:activity:2087"
    assert funding["status"] == "ongoing"
    assert funding["monetary_amount_value"] == 184300
    assert isinstance(funding["monetary_amount_value"], float)
    assert funding["monetary_amount_currency"] == "EUR"
    assert "name" not in funding
    assert sorted(rows[0]["identifiers"]) == ["local=2025DRI01234", "oscar=oscar:activity:2087"]
    rows = await _run("MATCH (f:Funding)-[r]->(l:Literal) RETURN count(r) AS n")
    assert rows[0]["n"] == 0

    rows = await _run(
        "MATCH (a)-[r:PROVIDES]->(:Funding {uid: 'oscar:activity:2087'}) "
        "RETURN a.uid AS agent, r.position AS position")
    assert rows == [{"agent": "test-fondation", "position": "funder"}]

    rows = await _run(
        "MATCH (app:FundingApplication)-[:REQUESTS]->(:Funding {uid: 'oscar:activity:2087'}) "
        "RETURN app.uid AS uid, app.status AS status")
    assert rows == [{"uid": "oscar:activity:2087:application", "status": "accepted"}]
    rows = await _run(
        "MATCH (a)-[r:IS_REQUESTER_IN]->(:FundingApplication) "
        "RETURN a.uid AS agent, r.position AS position ORDER BY agent")
    assert rows == [
        {"agent": "test-ckervella", "position": "principal_investigator"},
        {"agent": "test-lferrandi", "position": "principal_investigator"},
        {"agent": "test-univ", "position": "coordinator"},
    ]
    rows = await _run(
        "MATCH (a)-[r:IS_ADDRESSEE_OF]->(:FundingApplication) "
        "RETURN a.uid AS agent, r.position AS position")
    assert rows == [{"agent": "test-fondation", "position": "funder"}]


async def test_application_without_status(project_event_json_data, shared_agents):
    """
    Given an application without status
    When it is written
    Then the application node has no status property
    """
    data = project_event_json_data("created_tides")
    del data["projects_event"]["data"]["fundings"][0]["application"]["status"]
    await _dao().write_project(_project(data), shared_agents)
    rows = await _run("MATCH (a:FundingApplication) RETURN a AS application")
    assert "status" not in rows[0]["application"]


async def test_skipped_agents_are_left_out(project_event_json_data, shared_agents):
    """
    Given agents missing from the resolved agents
    When the project is written
    Then their contributions and edges are not created, and the rest is written
    """
    agents = dict(shared_agents)
    del agents["oscar:person:9311"]
    del agents["oscar:organization:6412"]
    await _dao().write_project(_project(project_event_json_data("created_tides")), agents)
    rows = await _run("MATCH (c:ProjectContribution) RETURN c.uid AS uid ORDER BY uid")
    assert [r["uid"] for r in rows] == [
        "oscar:activityorganization:5521",
        "oscar:participation:1042:9412:principal_investigator"]
    rows = await _run("MATCH (a)-[:IS_REQUESTER_IN]->(:FundingApplication) RETURN a.uid AS uid")
    assert rows == [{"uid": "test-lferrandi"}]


async def test_replacement_keeps_present_nodes(project_event_json_data, shared_agents):
    """
    Given created_tides written, and then a version with an extra funding
    When a version without that funding and without one contribution is written
    Then the removed funding, its application and the contribution are gone, the remaining
    nodes keep their element id, and shared agents and literals are still there
    """
    dao = _dao()
    data = project_event_json_data("created_tides")
    project_data = data["projects_event"]["data"]
    second_funding = {
        "identifiers": [{"type": "oscar", "value": "oscar:activity:2088"}],
        "status": "granted", "providers": [],
        "application": {"identifiers": [{"type": "oscar",
                                         "value": "oscar:activity:2088:application"}],
                        "addressees": [], "requesters": []}}
    project_data["fundings"].append(second_funding)
    await dao.write_project(_project(data), shared_agents)
    before = {r["uid"]: r["id"] for r in await _run(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding "
        "OR n:FundingApplication RETURN n.uid AS uid, elementId(n) AS id")}
    assert "oscar:activity:2088:application" in before

    project_data["fundings"].pop()
    project_data["contributions"] = [
        c for c in project_data["contributions"]
        if c["identifiers"][0]["value"] != "oscar:participation:1042:9412:principal_investigator"]
    project_data["status"] = "completed"
    status = await dao.write_project(_project(data), shared_agents)
    assert status == Neo4jDAO.Status.UPDATED

    after = {r["uid"]: r["id"] for r in await _run(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding "
        "OR n:FundingApplication RETURN n.uid AS uid, elementId(n) AS id")}
    removed = {"oscar:activity:2088", "oscar:activity:2088:application",
               "oscar:participation:1042:9412:principal_investigator"}
    assert set(after) == set(before) - removed
    assert all(after[uid] == before[uid] for uid in after)

    rows = await _run("MATCH (p:Project {uid: 'oscar:project:1042'}) RETURN p.status AS status")
    assert rows == [{"status": "completed"}]
    rows = await _run("MATCH (p:Person {uid: 'test-lferrandi'}) "
                      "OPTIONAL MATCH (p)-[r]->() RETURN count(r) AS n")
    assert rows == [{"n": 1}]  # still requester in the application
    rows = await _run("MATCH (l:Literal {type: 'project_name'}) RETURN count(l) AS n")
    assert rows == [{"n": 1}]
    rows = await _run(
        "MATCH ()-[r:HAS_NAME|HAS_DESCRIPTION|HAS_IDENTIFIER]->() RETURN type(r) AS t, "
        "count(r) AS n ORDER BY t")
    assert rows == [{"t": "HAS_DESCRIPTION", "n": 3}, {"t": "HAS_IDENTIFIER", "n": 3},
                    {"t": "HAS_NAME", "n": 1}]


async def test_description_removed(project_event_json_data, shared_agents):
    """
    Given a project with an internal description
    When an update without internal description is written
    Then the project has no internal description edge, and the literal remains
    """
    dao = _dao()
    data = project_event_json_data("created_tides")
    project_data = data["projects_event"]["data"]
    project_data["internal_description"] = [{"value": "Internal notes", "language": "fr"}]
    await dao.write_project(_project(data), shared_agents)
    del project_data["internal_description"]
    await dao.write_project(_project(data), shared_agents)
    rows = await _run("MATCH (:Project)-[r:HAS_DESCRIPTION {type: 'internal'}]->() "
                      "RETURN count(r) AS n")
    assert rows == [{"n": 0}]
    rows = await _run("MATCH (t:TextLiteral {value: 'Internal notes'}) RETURN count(t) AS n")
    assert rows == [{"n": 1}]


async def test_contribution_agent_is_repointed(project_event_json_data, shared_agents):
    """
    Given a contribution written from an external person
    When it is written again with another resolved agent
    Then it is linked from the new agent only
    """
    dao = _dao()
    project = _project(project_event_json_data("created_tides"))
    await dao.write_project(project, shared_agents)
    agents = dict(shared_agents)
    agents["oscar:person:9412"] = agents["oscar:person:9311"]
    await dao.write_project(project, agents)
    rows = await _run(
        "MATCH (a)-[:HAS_CONTRIBUTION]->(c:ProjectContribution "
        "{uid: 'oscar:participation:1042:9412:principal_investigator'}) RETURN a.uid AS uid")
    assert rows == [{"uid": "test-ckervella"}]


async def test_delete_project(project_event_json_data, shared_agents):
    """
    Given two projects sharing agents
    When one is deleted
    Then its owned nodes are gone, and agents, literals and the other project are untouched
    """
    dao = _dao()
    await dao.write_project(_project(project_event_json_data("created_tides")), shared_agents)
    await dao.write_project(_project(project_event_json_data("updated_aborted_project")),
                            shared_agents)
    await dao.write_project(_project(project_event_json_data("updated_work_packages")),
                            shared_agents)
    assert await dao.delete_project("oscar:project:1042") is True

    rows = await _run(
        "MATCH (n) WHERE n:Project OR n:ProjectContribution OR n:Funding "
        "OR n:FundingApplication RETURN n.uid AS uid ORDER BY uid")
    assert [r["uid"] for r in rows] == [
        "oscar:activity:3002", "oscar:activity:3002:application",
        "oscar:activityorganization:6001", "oscar:project:2001", "oscar:project:2003",
        "oscar:workpackage:31", "oscar:workpackage:32", "oscar:workpackageperson:77"]
    rows = await _run("MATCH (n) WHERE n.uid STARTS WITH 'test-' RETURN count(n) AS n")
    assert rows == [{"n": 5}]
    rows = await _run(
        "MATCH (l:Literal {value: 'Trade, Identity and Exchange on the Southern Shores. "
        "Coastal Communities in Late Antique Gaul'}) RETURN count(l) AS n")
    assert rows == [{"n": 1}]
    rows = await _run(
        "MATCH ({uid: 'test-fondation'})-[r:PROVIDES]->(:Funding {uid: 'oscar:activity:3002'}) "
        "RETURN count(r) AS n")
    assert rows == [{"n": 1}]


async def test_delete_missing_project_is_noop():
    """
    Given no project in the graph
    When a project is deleted
    Then nothing happens
    """
    assert await _dao().delete_project("oscar:project:404") is False


async def test_message_hash(project_event_json_data, shared_agents):
    """
    Given a written project
    When its message hash is written, read and cleared
    Then the stored value follows
    """
    dao = _dao()
    project = _project(project_event_json_data("updated_work_packages"))
    assert await dao.get_message_hash(project.uid) is None
    await dao.write_project(project, shared_agents, message_hash="abc")
    assert await dao.get_message_hash(project.uid) == "abc"
    await dao.set_message_hash(project.uid, "def")
    assert await dao.get_message_hash(project.uid) == "def"
    await dao.set_message_hash(project.uid, None)
    assert await dao.get_message_hash(project.uid) is None
    rows = await _run("MATCH (p:WorkPackage) WHERE p.message_hash IS NOT NULL RETURN count(p) AS n")
    assert rows == [{"n": 0}]


# Funding moved to another project

async def _funding_state(funding_uid: str) -> dict | None:
    """The funding, its application and their edges, or None if the funding is gone"""
    rows = await _run(
        "MATCH (f:Funding {uid: $uid}) "
        "OPTIONAL MATCH (a:FundingApplication)-[:REQUESTS]->(f) "
        "RETURN [(p)-[:FUNDED_BY]->(f) | p.uid] AS funded, "
        "[(o)-[r:PROVIDES]->(f) | o.uid + ':' + r.position] AS providers, "
        "a.uid AS application, "
        "[(x)-[r:IS_REQUESTER_IN]->(a) | x.uid + ':' + r.position] AS requesters, "
        "[(x)-[r:IS_ADDRESSEE_OF]->(a) | x.uid + ':' + r.position] AS addressees",
        uid=funding_uid)
    if not rows:
        return None
    return {key: sorted(value) if isinstance(value, list) else value
            for key, value in rows[0].items()}


async def _write(data: dict, agents: dict[str, ResolvedAgent]) -> None:
    await _dao().write_project(_project(data), agents)


async def _funding_moved_to_b(project_event_json_data, shared_agents) -> dict:
    """
    Write A (oscar:project:2101) with the funding, then B (oscar:project:2102) with it.
    :return: the state of the funding linked to B only
    """
    tides = project_event_json_data("created_tides")
    await _write(tides_variant(tides, 2101), shared_agents)
    await _write(tides_variant(tides, 2102, with_contributions=False), shared_agents)
    state = await _funding_state(MOVED_FUNDING_UID)
    assert state is not None and state["application"] is not None
    assert state["providers"] and state["requesters"] and state["addressees"]
    return {**state, "funded": ["oscar:project:2102"]}


async def test_funding_moved_then_former_project_updated(project_event_json_data,
                                                         shared_agents):
    """
    Given a funding written with project A, then with project B
    When A is updated without the funding
    Then the funding, its application and their edges remain, linked to B only
    """
    expected = await _funding_moved_to_b(project_event_json_data, shared_agents)

    await _write(tides_variant(project_event_json_data("created_tides"), 2101,
                               with_funding=False), shared_agents)

    assert await _funding_state(MOVED_FUNDING_UID) == expected


async def test_funding_moved_then_former_project_deleted(project_event_json_data,
                                                         shared_agents):
    """
    Given a funding written with project A, then with project B
    When A is deleted
    Then the funding, its application and their edges remain, linked to B only
    """
    expected = await _funding_moved_to_b(project_event_json_data, shared_agents)

    assert await _dao().delete_project("oscar:project:2101")

    assert await _funding_state(MOVED_FUNDING_UID) == expected


async def test_funding_moved_after_former_project_update(project_event_json_data,
                                                         shared_agents):
    """
    Given a funding written with project A, then A updated without it
    When B is written with the funding
    Then the funding is linked to B only
    """
    tides = project_event_json_data("created_tides")
    await _write(tides_variant(tides, 2101), shared_agents)
    await _write(tides_variant(tides, 2101, with_funding=False), shared_agents)
    await _write(tides_variant(tides, 2102, with_contributions=False), shared_agents)

    state = await _funding_state(MOVED_FUNDING_UID)
    assert state is not None and state["funded"] == ["oscar:project:2102"]
    assert state["application"] == f"{MOVED_FUNDING_UID}:application"


async def test_funding_moved_between_parts(project_event_json_data, shared_agents):
    """
    Given a funding of the first work package of a project
    When the project is written with the funding under the second work package
    Then the funding is linked to the second work package only
    """
    data = project_event_json_data("updated_work_packages")
    funding = tides_variant(project_event_json_data("created_tides"), 2001)[
        "projects_event"]["data"]["fundings"][0]
    parts = data["projects_event"]["data"]["parts"]
    parts[0]["fundings"] = [funding]
    await _write(data, shared_agents)
    parts[0]["fundings"], parts[1]["fundings"] = [], [funding]
    await _write(data, shared_agents)

    state = await _funding_state(MOVED_FUNDING_UID)
    assert state is not None and state["funded"] == ["oscar:workpackage:32"]


async def test_funding_moved_leaves_other_fundings(project_event_json_data, shared_agents):
    """
    Given project A with two fundings
    When B is written with one of them
    Then A's other funding, its application and their edges are unchanged
    """
    tides = project_event_json_data("created_tides")
    await _write(tides_variant(tides, 2101, extra_funding=True), shared_agents)
    before = await _funding_state(OTHER_FUNDING_UID)
    assert before is not None and before["funded"] == ["oscar:project:2101"]

    await _write(tides_variant(tides, 2102, with_contributions=False), shared_agents)

    assert await _funding_state(OTHER_FUNDING_UID) == before
