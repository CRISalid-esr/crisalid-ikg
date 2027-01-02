from datetime import date

import pytest
import pytest_asyncio

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.models.agent_identifiers import OrganizationIdentifier, PersonIdentifier
from app.models.lookups.agent_reference import AgentReference
from app.models.identifier_types import OrganizationIdentifierType, PersonIdentifierType
from app.models.literal import Literal
from app.models.organization_unit import DoctoralSchool, Institution, InstitutionSubdivision, \
    OrganizationBase, ResearchUnit, Team
from app.models.people import Person
from app.models.responsibility_positions import ResponsibilityPosition
from app.services.responsibilities.responsibility_service import ResponsibilityService

ORGANIZATION_CLASSES = {
    cls.__name__: cls
    for cls in (DoctoralSchool, Institution, InstitutionSubdivision, ResearchUnit, Team)
}


def get_dao(model=None):
    """Get the DAO of a model"""
    return AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_dao(model)


async def run_setup() -> None:
    """Run the graph setup, as a startup of the application does"""
    await AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_setup().run()


async def run_query(query: str, **parameters) -> list[dict]:
    """Run a Cypher query"""
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, parameters)
            return [record.data() async for record in result]


async def create_person(local: str, display_name: str, external: bool = False,
                        **identifiers: str) -> str:
    """Create a person, whose identifiers may be shared with others; return their uid"""
    person = Person(
        uid=f"local-{local}",
        display_name=display_name,
        external=external,
        identifiers=[PersonIdentifier(type=PersonIdentifierType.LOCAL, value=local)])
    await get_dao(Person).create(person)
    # The DAO refuses to create a person with an identifier already in the graph
    for identifier_type, value in identifiers.items():
        await run_query(
            "MATCH (p:Person {uid: $uid}) "
            "MERGE (i:AgentIdentifier {type: $type, value: $value}) "
            "MERGE (p)-[:HAS_IDENTIFIER]->(i)",
            uid=person.uid, type=identifier_type, value=value)
    return person.uid


async def create_organization(label: str, name: str, acronym: str | None = None,
                              external: bool = False, **identifiers: str) -> str:
    """Create an organisation unit; return its uid"""
    organization = ORGANIZATION_CLASSES[label](
        long_labels=[Literal(value=name, language="fr")],
        short_labels=[Literal(value=acronym, language="fr")] if acronym else [],
        external=external,
        identifiers=[OrganizationIdentifier(type=OrganizationIdentifierType(key), value=value)
                     for key, value in identifiers.items()])
    await get_dao(OrganizationBase).create(organization)
    return organization.uid


async def create_responsibility(person_uid: str, organization_uid: str, position_code: str,
                                start: str | None = None, end: str | None = None, **values):
    """Create a responsibility from uids and ISO dates"""
    return await ResponsibilityService().create(
        person=AgentReference(uid=person_uid),
        organization=AgentReference(uid=organization_uid),
        position_code=position_code,
        start_date=date.fromisoformat(start) if start else None,
        end_date=date.fromisoformat(end) if end else None,
        source="cli",
        **values)


@pytest.fixture(name="positions_file")
def fixture_positions_file(tmp_path, monkeypatch):
    """
    Function that writes the institution's responsibilities file and configures its path
    """
    path = tmp_path / "responsibilities.yaml"

    def _write(content: str) -> str:
        path.write_text(content, encoding="utf8")
        monkeypatch.setattr(get_app_settings(), "responsibilities_config_file", str(path))
        return str(path)

    return _write


@pytest_asyncio.fixture(name="responsibility_positions")
async def fixture_responsibility_positions(reset_graph):  # pylint: disable=unused-argument
    """
    Load the default positions, and two local ones, in the graph emptied before each test
    """
    await run_setup()
    await get_dao(ResponsibilityPosition).refresh([
        ResponsibilityPosition(
            generic_code="P10", local_code="VP_RECHERCHE",
            labels=[Literal(value="Vice-président/Vice-présidente Recherche", language="fr")]),
        ResponsibilityPosition(
            generic_code="D30", local_code="DIR_LABO",
            labels=[Literal(value="Directeur/Directrice de laboratoire", language="fr")]),
    ])


@pytest_asyncio.fixture(name="director_uid")
async def fixture_director_uid() -> str:
    """An internal person"""
    return await create_person("jdoe", "Jane Doe", orcid="0000-0001-2345-6789")


@pytest_asyncio.fixture(name="unit_uid")
async def fixture_unit_uid() -> str:
    """An internal research unit"""
    return await create_organization(
        "ResearchUnit", "Centre d'histoire maritime", acronym="CHM", local="U123")


@pytest_asyncio.fixture(name="university_uid")
async def fixture_university_uid() -> str:
    """An internal institution"""
    return await create_organization(
        "Institution", "Université Exemple", local="UNIV", uai="0123456X")


@pytest_asyncio.fixture(name="external_university_uid")
async def fixture_external_university_uid() -> str:
    """An external institution, with the same UAI as the internal one"""
    return await create_organization(
        "Institution", "Université Exemple", external=True, uai="0123456X")
