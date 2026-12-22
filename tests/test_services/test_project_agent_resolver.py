import logging

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.models.authority_organization_state import AuthorityOrganizationState
from app.models.identifier_types import PersonIdentifierType
from app.models.people import Person
from app.models.projects.project_agents import (
    ProjectAgentLabel, ResolvedAgent, SKIPPED_AGENT,
)
from app.models.projects.project_event import (
    EmbeddedOrganisation, EmbeddedPerson, ProjectsEventMessage,
)
from app.models.source_organizations import SourceOrganization
from app.models.source_people import SourcePerson
from app.services.authority_organizations.authority_organization_service import \
    AuthorityOrganizationService
from app.services.people.people_service import PeopleService
from app.services.projects.project_agent_resolver import ProjectAgentResolver
from app.services.source_contributors.source_organization_service import \
    SourceOrganizationService
from app.services.source_contributors.source_person_service import SourcePersonService

PROJECT_UID = "oscar:project:1042"

LARIV = {"entity": "organisation", "name": "LARIV",
         "identifiers": [{"type": "oscar", "value": "oscar:organization:6410"},
                         {"type": "nns", "value": "200012345X"},
                         {"type": "local", "value": "U990"}]}
FONDATION = {"entity": "organisation", "name": "Fondation Exemple",
             "identifiers": [{"type": "oscar", "value": "oscar:organization:6415"}]}
UNIV = {"entity": "organisation", "name": "Université Exemple",
        "identifiers": [{"type": "oscar", "value": "oscar:organization:6412"},
                        {"type": "siret", "value": "12345678900011"},
                        {"type": "uai", "value": "0999999X"}]}
CKERVELLA = {"entity": "person", "given_name": "Claire", "family_name": "Kervella",
             "identifiers": [{"type": "oscar", "value": "oscar:person:9311"},
                             {"type": "local", "value": "ckervella"},
                             {"type": "eppn", "value": "ckervella@univ-example.fr"}]}
FERRANDI = {"entity": "person", "given_name": "Luca", "family_name": "Ferrandi",
            "identifiers": [{"type": "oscar", "value": "oscar:person:9412"}]}


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return [record.data() async for record in result]


async def _count(label: str) -> int:
    rows = await _run(f"MATCH (n:{label}) RETURN count(n) AS n")
    return rows[0]["n"]


def _organisation(data: dict) -> EmbeddedOrganisation:
    return EmbeddedOrganisation.model_validate(data)


def _person(data: dict) -> EmbeddedPerson:
    return EmbeddedPerson.model_validate(data)


def _dao(model):
    return AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_dao(model)


async def _hal_authority_state(identifiers: list[dict], name: str) -> str:
    """Consolidate a HAL source organization into an authority state; return its uid"""
    service = SourceOrganizationService()
    source = SourceOrganization(source="hal", source_identifier="h-1", name=name,
                                identifiers=identifiers)
    await service.create_or_update_source_organization(source)
    cluster = await service.get_cluster(source.uid)
    root = await AuthorityOrganizationService().get_or_create_authority_organization(cluster)
    return AuthorityOrganizationService.elect_authority_organization(root, {source.uid})


# Organisations with a local identifier

async def test_organisation_with_known_local(persisted_project_research_unit_lariv):
    """
    Given a directory structure with local identifier U990
    When an organisation with that local identifier is resolved
    Then it resolves to the structure, and no source or authority organisation is created
    """
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_organisation(LARIV), "host")
    assert resolution == ResolvedAgent(uid=persisted_project_research_unit_lariv.uid,
                                       label=ProjectAgentLabel.ORGANIZATION_UNIT)
    assert await _count("SourceOrganization") == 0
    assert await _count("AuthorityOrganization") == 0


async def test_organisation_with_unknown_local(caplog):
    """
    Given no directory structure with local identifier U990
    When an organisation with local U990 and an nns is resolved
    Then it is skipped with an error, and no source or authority organisation is created
    """
    resolver = ProjectAgentResolver(PROJECT_UID)
    with caplog.at_level(logging.ERROR):
        resolution = await resolver.resolve(_organisation(LARIV), "host_structure")
    assert resolution is SKIPPED_AGENT
    assert resolver.skipped
    assert PROJECT_UID in caplog.text
    assert "oscar:organization:6410" in caplog.text
    assert "host_structure" in caplog.text
    assert await _count("SourceOrganization") == 0
    assert await _count("AuthorityOrganization") == 0


# Organisations without a local identifier

async def test_funder_with_only_oscar_key():
    """
    Given no organisation named Fondation Exemple in the graph
    When an organisation with only an oscar key is resolved
    Then an oscar source organisation exists and it resolves to an authority organisation
    named after it
    """
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(
        _organisation(FONDATION), "funder")
    assert resolution.label == ProjectAgentLabel.AUTHORITY_ORGANIZATION
    source = await SourceOrganizationService().get_source_organization_by_uid(
        "oscar-oscar:organization:6415")
    assert source.source_identifier == "oscar:organization:6415"
    assert source.identifiers == []
    state: AuthorityOrganizationState = await _dao(AuthorityOrganizationState) \
        .get_authority_organization_state_by_uid(resolution.uid)
    assert "Fondation Exemple" in state.display_names


async def test_organisation_sharing_siret():
    """
    Given an authority organisation consolidated from a HAL source organisation with a siret
    When an Oscar organisation with that siret and no local is resolved
    Then it resolves to the same state, which keeps the names of both sources
    """
    state_uid = await _hal_authority_state(
        [{"type": "siret", "value": "12345678900011"}], "Univ. Exemple (HAL)")
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_organisation(UNIV), "coord")
    assert resolution == ResolvedAgent(uid=state_uid,
                                       label=ProjectAgentLabel.AUTHORITY_ORGANIZATION)
    state = await _dao(AuthorityOrganizationState).get_authority_organization_state_by_uid(
        state_uid)
    assert "Univ. Exemple (HAL)" in state.display_names
    assert "Université Exemple" in state.display_names


async def test_organisation_sharing_vat():
    """
    Given an authority organisation holding a vat number
    When an Oscar organisation with that vat number is resolved
    Then it resolves to that authority organisation
    """
    state_uid = await _hal_authority_state(
        [{"type": "vat", "value": "FR00123456789"}], "Exemple SAS")
    organisation = {"entity": "organisation", "name": "Exemple",
                    "identifiers": [{"type": "oscar", "value": "oscar:organization:7000"},
                                    {"type": "vat", "value": "FR00123456789"}]}
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(
        _organisation(organisation), "funder")
    assert resolution.uid == state_uid


async def test_same_organisation_resolved_twice():
    """
    Given an organisation resolved for a first project
    When it is resolved for a second project
    Then it resolves to the same authority organisation and no source organisation is added
    """
    first = await ProjectAgentResolver(PROJECT_UID).resolve(_organisation(FONDATION), "funder")
    second = await ProjectAgentResolver("oscar:project:2003").resolve(
        _organisation(FONDATION), "funder")
    assert first == second
    assert await _count("SourceOrganization") == 1
    assert await _count("AuthorityOrganizationState") == 1


# Persons with a directory identifier

async def test_person_matched_by_login(persisted_project_person_ckervella):
    """
    Given an internal person with login ckervella
    When a person with that login and eppn is resolved
    Then it resolves to that person, without source or external person
    """
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(CKERVELLA), "pi")
    assert resolution == ResolvedAgent(uid=persisted_project_person_ckervella.uid,
                                       label=ProjectAgentLabel.PERSON)
    assert await _count("SourcePerson") == 0
    assert await _count("Person") == 1


async def test_person_matched_by_eppn_only():
    """
    Given an internal person with the eppn but another login
    When a person with login ckervella and that eppn is resolved
    Then it resolves to that person
    """
    await PeopleService().create_person(Person(
        display_name="Claire Kervella",
        identifiers=[{"type": "local", "value": "claire.kervella"},
                     {"type": "eppn", "value": "ckervella@univ-example.fr"}]))
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(CKERVELLA), "pi")
    assert resolution.label == ProjectAgentLabel.PERSON
    found = await _dao(Person).get(resolution.uid)
    assert found.get_identifier(PersonIdentifierType.EPPN).value == "ckervella@univ-example.fr"


async def test_login_and_eppn_disagree(caplog):
    """
    Given person A with login ckervella and person B with the eppn
    When a person with both identifiers is resolved
    Then it resolves to A with a warning
    """
    service = PeopleService()
    await service.create_person(Person(
        display_name="Claire Kervella",
        identifiers=[{"type": "local", "value": "ckervella"}]))
    await service.create_person(Person(
        display_name="Claire Kervella-Martin",
        identifiers=[{"type": "local", "value": "ckmartin"},
                     {"type": "eppn", "value": "ckervella@univ-example.fr"}]))
    with caplog.at_level(logging.WARNING):
        resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(CKERVELLA), "pi")
    rows = await _run(
        "MATCH (p:Person)-[:HAS_IDENTIFIER]->(:AgentIdentifier {type: 'local', "
        "value: 'ckervella'}) RETURN p.uid AS uid")
    assert resolution.uid == rows[0]["uid"]
    assert "login match" in caplog.text


async def test_unknown_directory_person(caplog):
    """
    Given no internal person with the login or eppn
    When the person is resolved
    Then it is skipped with an error, and no source or external person is created
    """
    with caplog.at_level(logging.ERROR):
        resolution = await ProjectAgentResolver(PROJECT_UID).resolve(
            _person(CKERVELLA), "principal_investigator")
    assert resolution is SKIPPED_AGENT
    assert "oscar:person:9311" in caplog.text
    assert "principal_investigator" in caplog.text
    assert await _count("SourcePerson") == 0
    assert await _count("Person") == 0


# Persons without a directory identifier

async def test_new_external_researcher():
    """
    When a person with only an oscar key is resolved
    Then an oscar source person exists and it resolves to a new external person
    """
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(FERRANDI), "pi")
    person = await _dao(Person).get(resolution.uid)
    assert person.external
    assert person.display_name == "Luca Ferrandi"
    rows = await _run(
        "MATCH (p:Person {uid: $uid})-[:RECORDED_BY]->(s:SourcePerson) "
        "RETURN s.uid AS uid, s.source AS source", uid=resolution.uid)
    assert rows == [{"uid": "oscar-oscar:person:9412", "source": "oscar"}]


async def test_external_researcher_resolved_twice():
    """
    Given a person resolved for a first project
    When it is resolved for a second project
    Then it resolves to the same external person
    """
    first = await ProjectAgentResolver(PROJECT_UID).resolve(_person(FERRANDI), "pi")
    second = await ProjectAgentResolver("oscar:project:2001").resolve(_person(FERRANDI), "pm")
    assert first == second
    assert await _count("Person") == 1


async def test_external_researcher_known_from_publications():
    """
    Given an external person recorded by a HAL source person with an orcid
    When an Oscar person with that orcid is resolved
    Then it resolves to that external person
    """
    hal_person = SourcePerson(source="hal", source_identifier="555", name="L. Ferrandi",
                              identifiers=[{"type": "orcid", "value": "0000-0002-1825-0097"}])
    await SourcePersonService().create_or_update_source_person(hal_person)
    await _dao(Person).create(Person(uid=hal_person.uid, display_name="L. Ferrandi",
                                     external=True))
    await _dao(SourcePerson).link_to_person([hal_person.uid], hal_person.uid)

    data = dict(FERRANDI)
    data["identifiers"] = FERRANDI["identifiers"] + [
        {"type": "orcid", "value": "0000-0002-1825-0097"}]
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(data), "pi")
    assert resolution.uid == hal_person.uid
    assert await _count("Person") == 1


async def test_homonym_of_internal_person():
    """
    Given an internal person named Luca Ferrandi
    When an Oscar person of the same name with only an oscar key is resolved
    Then it resolves to a new external person
    """
    await PeopleService().create_person(Person(
        display_name="Luca Ferrandi",
        names=[{"first_names": [{"value": "Luca"}], "last_names": [{"value": "Ferrandi"}]}],
        identifiers=[{"type": "local", "value": "lferrandi"}]))
    resolution = await ProjectAgentResolver(PROJECT_UID).resolve(_person(FERRANDI), "pi")
    person = await _dao(Person).get(resolution.uid)
    assert person.external
    assert await _count("Person") == 2


# Cache

async def test_agent_resolved_once_per_message(project_event_json_data, monkeypatch):
    """
    Given a person embedded as contributor and as requester
    When the project is resolved
    Then the person is resolved once and both uses point to the same agent
    """
    project = ProjectsEventMessage.model_validate(
        project_event_json_data("created_tides")).projects_event.data
    resolver = ProjectAgentResolver(project.uid)
    calls = []
    original = resolver._resolve_person_through_source  # pylint: disable=protected-access

    async def counting(person):
        calls.append(person.oscar_key)
        return await original(person)

    monkeypatch.setattr(resolver, "_resolve_person_through_source", counting)
    agents = await resolver.resolve_project(project)
    assert calls == ["oscar:person:9412"]
    assert agents["oscar:person:9412"].label == ProjectAgentLabel.PERSON
    # ckervella and LARIV are not in the graph
    assert "oscar:person:9311" not in agents
    assert "oscar:organization:6410" not in agents
    assert resolver.skipped
    assert await _count("Person") == 1
    assert await _count("SourceOrganization") == 2
