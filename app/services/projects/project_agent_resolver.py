from loguru import logger

from app.config import get_app_settings
from app.errors.conflict_error import ConflictError
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.generic.dao_factory import DAOFactory
from app.graph.neo4j.organization_unit_dao import OrganizationUnitDAO
from app.graph.neo4j.person_dao import PersonDAO
from app.graph.neo4j.source_person_dao import SourcePersonDAO
from app.models.identifier_types import PersonIdentifierType, OrganizationIdentifierType
from app.models.literal import Literal
from app.models.organization_unit import OrganizationBase
from app.models.people import Person
from app.models.people_names import PersonName
from app.models.projects.project_agents import (
    AgentResolution, ProjectAgentLabel, ResolvedAgent, SKIPPED_AGENT,
)
from app.models.projects.project_event import (
    EmbeddedOrganisation, EmbeddedPerson, ProjectNodeMessage,
)
from app.models.source_organizations import SourceOrganization
from app.models.source_people import SourcePerson
from app.services.authority_organizations.authority_organization_service import \
    AuthorityOrganizationService
from app.services.source_contributors.source_organization_service import SourceOrganizationService
from app.services.source_contributors.source_person_service import SourcePersonService

OSCAR_SOURCE = "oscar"
_DIRECTORY_PERSON_KEYS = (PersonIdentifierType.LOCAL.value, PersonIdentifierType.EPPN.value)


class ProjectAgentResolver:
    """
    Resolve the persons and organisations embedded in one project message to graph agents.

    - Organisation with a `local` identifier: the directory structure holding it, else skipped.
    - Organisation without `local`: source organisation of source `oscar`, consolidated
      into an authority organisation (state or root).
    - Person with `local` or `eppn`: the internal person holding it (`local` first),
      else skipped.
    - Person without them: source person of source `oscar`, linked to a person sharing
      one of its identifiers, else to the person it already records, else to a new
      external person. No name matching.

    Resolutions are cached per instance (one instance per message), keyed by the `oscar`
    key of the embedded agent.
    """

    def __init__(self, project_uid: str):
        self.project_uid = project_uid
        self._cache: dict[str, AgentResolution] = {}
        self.source_organization_service = SourceOrganizationService()
        self.authority_organization_service = AuthorityOrganizationService()
        self.source_person_service = SourcePersonService()

    @property
    def resolved_agents(self) -> dict[str, ResolvedAgent]:
        """Resolved agents of the message so far, keyed by their `oscar` key"""
        return {key: value for key, value in self._cache.items()
                if isinstance(value, ResolvedAgent)}

    @property
    def skipped(self) -> bool:
        """True if at least one agent of the message was skipped"""
        return any(value is SKIPPED_AGENT for value in self._cache.values())

    async def resolve_project(self, project: ProjectNodeMessage) -> dict[str, ResolvedAgent]:
        """
        Resolve every agent embedded in a project and its parts

        :param project: top-level project node
        :return: resolved agents, keyed by their `oscar` key (skipped agents are absent)
        """
        for node in project.iter_nodes():
            for contribution in node.contributions:
                await self.resolve(contribution.contributor,
                                   f"contributor ({contribution.role.value}) of {node.uid}")
            for funding in node.fundings:
                for provider in funding.providers:
                    await self.resolve(provider.organisation,
                                       f"provider ({provider.position.value}) of {funding.uid}")
                application = funding.application
                for addressee in application.addressees:
                    await self.resolve(
                        addressee.organisation,
                        f"addressee ({addressee.position.value}) of {application.uid}")
                for requester in application.requesters:
                    await self.resolve(
                        requester.agent,
                        f"requester ({requester.position.value}) of {application.uid}")
        return self.resolved_agents

    async def resolve(self, agent: EmbeddedPerson | EmbeddedOrganisation,
                      role: str) -> AgentResolution:
        """
        Resolve one embedded agent

        :param agent: embedded person or organisation
        :param role: role or position of the agent in the message, for logging
        :return: the resolved agent, or SKIPPED_AGENT
        """
        key = agent.oscar_key
        if key not in self._cache:
            if isinstance(agent, EmbeddedOrganisation):
                self._cache[key] = await self._resolve_organisation(agent)
            else:
                self._cache[key] = await self._resolve_person(agent)
        resolution = self._cache[key]
        if resolution is SKIPPED_AGENT:
            logger.error(
                "Project {}: {} {} ({}) skipped as {}: no matching {} in the graph",
                self.project_uid, agent.entity, key, self._display_name(agent), role,
                "directory structure" if isinstance(agent, EmbeddedOrganisation)
                else "directory person")
        return resolution

    async def _resolve_organisation(self, organisation: EmbeddedOrganisation
                                    ) -> AgentResolution:
        local = organisation.identifier_value(OrganizationIdentifierType.LOCAL.value)
        if local is not None:
            dao: OrganizationUnitDAO = self._get_dao_factory().get_dao(OrganizationBase)
            organization_unit = await dao.find_by_identifier(
                OrganizationIdentifierType.LOCAL, local)
            if organization_unit is None:
                return SKIPPED_AGENT
            return ResolvedAgent(uid=organization_unit.uid,
                                 label=ProjectAgentLabel.ORGANIZATION_UNIT)
        return await self._resolve_organisation_through_authority(organisation)

    async def _resolve_organisation_through_authority(self,
                                                      organisation: EmbeddedOrganisation
                                                      ) -> AgentResolution:
        source_organization = SourceOrganization(
            source=OSCAR_SOURCE,
            source_identifier=organisation.oscar_key,
            name=organisation.name or organisation.short_name or organisation.oscar_key,
            identifiers=[i.model_dump() for i in organisation.identifiers
                         if i.type != organisation.OSCAR_IDENTIFIER_TYPE],
        )
        await self.source_organization_service.create_or_update_source_organization(
            source_organization)
        cluster = await self.source_organization_service.get_cluster(source_organization.uid)
        try:
            root = await self.authority_organization_service \
                .get_or_create_authority_organization(cluster)
        except ConflictError as e:
            logger.error(
                "Project {}: conflict while resolving organisation {} to an authority "
                "organization (cluster {}): {}",
                self.project_uid, organisation.oscar_key, [o.uid for o in cluster], e)
            return SKIPPED_AGENT
        uid = AuthorityOrganizationService.elect_authority_organization(
            root, {source_organization.uid})
        return ResolvedAgent(uid=uid, label=ProjectAgentLabel.AUTHORITY_ORGANIZATION)

    async def _resolve_person(self, person: EmbeddedPerson) -> AgentResolution:
        if any(person.identifier_value(key) for key in _DIRECTORY_PERSON_KEYS):
            return await self._resolve_directory_person(person)
        return await self._resolve_person_through_source(person)

    async def _resolve_directory_person(self, person: EmbeddedPerson) -> AgentResolution:
        person_dao: PersonDAO = self._get_dao_factory().get_dao(Person)
        matches: dict[str, Person] = {}
        for identifier_type in (PersonIdentifierType.LOCAL, PersonIdentifierType.EPPN):
            value = person.identifier_value(identifier_type.value)
            if value is None:
                continue
            found = await person_dao.find_by_identifier(identifier_type, value)
            if found is not None and not found.external:
                matches[identifier_type.value] = found
        if not matches:
            return SKIPPED_AGENT
        local_match = matches.get(PersonIdentifierType.LOCAL.value)
        eppn_match = matches.get(PersonIdentifierType.EPPN.value)
        if local_match and eppn_match and local_match.uid != eppn_match.uid:
            logger.warning(
                "Project {}: person {} has login and eppn matching two persons ({} and {}); "
                "the login match {} is kept",
                self.project_uid, person.oscar_key, local_match.uid, eppn_match.uid,
                local_match.uid)
        return ResolvedAgent(uid=(local_match or eppn_match).uid,
                             label=ProjectAgentLabel.PERSON)

    async def _resolve_person_through_source(self, person: EmbeddedPerson) -> AgentResolution:
        factory = self._get_dao_factory()
        person_dao: PersonDAO = factory.get_dao(Person)
        source_person_dao: SourcePersonDAO = factory.get_dao(SourcePerson)
        source_person = SourcePerson(
            source=OSCAR_SOURCE,
            source_identifier=person.oscar_key,
            name=self._display_name(person),
            first_name=person.given_name,
            last_name=person.family_name,
            identifiers=[i.model_dump() for i in person.identifiers
                         if i.type != person.OSCAR_IDENTIFIER_TYPE],
        )
        await self.source_person_service.create_or_update_source_person(source_person)

        person_uid = await self._find_person_by_identifiers(person_dao, source_person)
        for external in (False, True):
            if person_uid is None:
                person_uid = await person_dao.get_person_uid_by_source_person_uid(
                    source_person.uid, external=external)
        if person_uid is None:
            person_uid = await self._create_external_person(person_dao, source_person)
        await source_person_dao.link_to_person([source_person.uid], person_uid)
        return ResolvedAgent(uid=person_uid, label=ProjectAgentLabel.PERSON)

    @staticmethod
    async def _find_person_by_identifiers(person_dao: PersonDAO,
                                          source_person: SourcePerson) -> str | None:
        identifiers = [i.model_dump() for i in source_person.identifiers]
        if not identifiers:
            return None
        candidates = await person_dao.find_candidates_by_identifiers(identifiers)
        if not candidates:
            return None
        # internal persons first, then a stable order
        candidates.sort(key=lambda c: (bool(c["external"]), c["person_uid"]))
        return candidates[0]["person_uid"]

    @staticmethod
    async def _create_external_person(person_dao: PersonDAO,
                                      source_person: SourcePerson) -> str:
        names = []
        if source_person.first_name and source_person.last_name:
            names = [PersonName(first_names=[Literal(value=source_person.first_name)],
                                last_names=[Literal(value=source_person.last_name)])]
        external_person = Person(uid=source_person.uid,
                                 display_name=source_person.name,
                                 names=names,
                                 external=True)
        try:
            person_uid, _, _ = await person_dao.create(external_person)
        except ConflictError:
            person_uid = external_person.uid
        return person_uid

    @staticmethod
    def _display_name(agent: EmbeddedPerson | EmbeddedOrganisation) -> str:
        if isinstance(agent, EmbeddedOrganisation):
            return agent.name or agent.short_name or agent.oscar_key
        name = " ".join(part for part in (agent.given_name, agent.family_name) if part)
        return name or agent.oscar_key

    @staticmethod
    def _get_dao_factory() -> DAOFactory:
        return AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
