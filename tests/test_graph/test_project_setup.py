from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_setup import Neo4jSetup


async def _run_setup() -> None:
    factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
    await factory.get_setup().run()


async def _run(query: str, **params) -> list:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]


async def test_project_constraints_exist_after_setup():
    """
    Given the graph setup has run
    When the constraints are listed
    Then the uniqueness constraints of the project subgraph exist
    """
    await _run_setup()
    rows = await _run(
        "SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties "
        "RETURN name, type, labelsOrTypes, properties")
    constraints = {row["name"]: row for row in rows}
    expected = {
        "project_uid_unique": ("Project", ["uid"]),
        "funding_uid_unique": ("Funding", ["uid"]),
        "funding_application_uid_unique": ("FundingApplication", ["uid"]),
        "project_contribution_uid_unique": ("ProjectContribution", ["uid"]),
        "project_identifier_unique_type_value": ("ProjectIdentifier", ["type", "value"]),
        "funding_identifier_unique_type_value": ("FundingIdentifier", ["type", "value"]),
    }
    for name, (label, properties) in expected.items():
        assert name in constraints
        assert constraints[name]["type"] in ("UNIQUENESS", "NODE_PROPERTY_UNIQUENESS")
        assert constraints[name]["labelsOrTypes"] == [label]
        assert constraints[name]["properties"] == properties


async def test_project_literals_are_embeddable_types():
    """
    Given project names and descriptions written without the Embeddable label
    When the setup migration runs
    Then they are labelled Embeddable and pending
    """
    assert "project_name" in Neo4jSetup._EMBEDDABLE_TYPES  # pylint: disable=protected-access
    assert "project_description" in Neo4jSetup._EMBEDDABLE_TYPES  # pylint: disable=protected-access
    await _run(
        "CREATE (:Literal {value: 'A project', language: 'en', type: 'project_name'}) "
        "CREATE (:TextLiteral {value: 'A description', language: 'en', key: 'k1', "
        "type: 'project_description'})")
    await _run_setup()
    rows = await _run(
        "MATCH (l) WHERE l.type IN ['project_name', 'project_description'] "
        "RETURN l.type AS type, l:Embeddable AS embeddable, "
        "l.embedding_status AS status")
    assert len(rows) == 2
    assert all(row["embeddable"] and row["status"] == "pending" for row in rows)
