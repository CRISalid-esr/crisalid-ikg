from datetime import date
from typing import Awaitable, Callable, Type, TypeVar, cast
from uuid import uuid4

from loguru import logger
from pydantic import BaseModel, ValidationError

from app.amqp.message_mode import MessageMode
from app.config import get_app_settings
from app.errors.not_found_error import NotFoundError
from app.errors.responsibility_error import ResponsibilityEventError, ResponsibilityRefusedError
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.generic.dao import DAO
from app.graph.neo4j.organization_unit_dao import OrganizationUnitDAO
from app.graph.neo4j.person_dao import PersonDAO
from app.graph.neo4j.responsibility_dao import ResponsibilityDAO
from app.graph.neo4j.responsibility_position_dao import ResponsibilityPositionDAO
from app.models.lookups.agent_reference import AgentReference
from app.models.lookups.agent_summaries import OrganizationUnitSummary, PersonSummary
from app.models.identifier_types import AgentIdentifierType, OrganizationIdentifierType, \
    PersonIdentifierType
from app.models.literal import Literal
from app.models.organization_unit import OrganizationBase
from app.models.people import Person
from app.models.lookups.responsibility_criteria import ResponsibilityCriteria
from app.models.responsibilities import Responsibility, ResponsibilityOrganization, \
    ResponsibilityPerson, ResponsibilityUpdate
from app.models.responsibility_positions import ResponsibilityPosition
from app.services.organizations.organization_unit_service import OrganizationUnitService
from app.services.people.people_service import PeopleService
from app.services.responsibilities.position_configuration import load_configured_positions

Summary = TypeVar("Summary", PersonSummary, OrganizationUnitSummary)


class ResponsibilityService:
    """
    Service to handle the responsibilities internal persons hold in internal organisation
    units, and the positions they refer to.

    Refused operations raise a ValueError (ResponsibilityRefusedError or NotFoundError)
    before anything is written.
    """

    # pylint: disable-next=too-many-arguments
    async def create(self, *, person: AgentReference, organization: AgentReference,
                     position_code: str, source: str,
                     start_date: date | None = None, end_date: date | None = None,
                     labels: list[Literal] | None = None) -> Responsibility:
        """
        Create a responsibility and publish the events of its person and organisation

        :param person: reference of the person, who must be internal
        :param organization: reference of the organisation unit, which must be internal
        :param position_code: code of a position that applies to the organisation
        :param source: where the responsibility comes from
        :param start_date: first day, if known
        :param end_date: last day, if known
        :param labels: one-off labels, at most one per language
        :return: the responsibility, as it is in the graph
        """
        person_found = await self.resolve_person(person)
        organization_found = await self.resolve_organization(organization)
        responsibility = self._validated(
            uid=str(uuid4()),
            person=ResponsibilityPerson(uid=person_found.uid),
            organization=ResponsibilityOrganization(
                uid=organization_found.uid, generic_type=organization_found.generic_type),
            position=await self._get_position(position_code),
            start_date=start_date,
            end_date=end_date,
            source=source,
            labels=labels or [],
        )
        self._check_applicability(responsibility)
        await self._get_dao().create(responsibility)
        await self._signal_ends_updated(
            responsibility.uid, "created", person_found.uid, organization_found.uid)
        return await self.get(responsibility.uid)

    async def update(self, uid: str, changes: ResponsibilityUpdate) -> Responsibility:
        """
        Change the position, dates or labels of a responsibility and publish the events of
        its person and organisation

        :param uid: uid of the responsibility
        :param changes: fields to change
        :return: the responsibility, as it is in the graph
        """
        current = await self.get(uid)
        values = {name: getattr(current, name) for name in Responsibility.model_fields}
        for name in ("start_date", "end_date"):
            if name in changes.model_fields_set:
                values[name] = getattr(changes, name)
        values["labels"] = self._updated_labels(current.labels, changes)
        values["position"] = await self._get_position(
            current.position.code if changes.position_code is None else changes.position_code)
        updated = self._validated(**values)
        self._check_applicability(updated)
        await self._get_dao().update(updated)
        await self._signal_ends_updated(
            uid, "updated", current.person.uid, current.organization.uid)
        return await self.get(uid)

    async def delete(self, uid: str) -> None:
        """
        Delete a responsibility and publish the events of its person and organisation

        :param uid: uid of the responsibility
        """
        ends = await self._get_dao().delete(uid)
        if ends is None:
            raise self._not_found(uid)
        await self._signal_ends_updated(
            uid, "deleted", ends.person_uid, ends.organization_uid)

    async def get(self, uid: str) -> Responsibility:
        """
        :param uid: uid of the responsibility
        :return: the responsibility
        :raises NotFoundError: if it does not exist
        """
        responsibility = await self._get_dao().get(uid)
        if responsibility is None:
            raise self._not_found(uid)
        return responsibility

    async def search(self, criteria: ResponsibilityCriteria) -> list[Responsibility]:
        """
        :param criteria: search criteria, combined with AND
        :return: the matching responsibilities
        """
        if criteria.position_code is not None:
            await self._get_position(criteria.position_code)
        return await self._get_dao().find(criteria)

    async def get_responsibilities_of_person(self, person_uid: str) -> list[Responsibility]:
        """
        :param person_uid: uid of the person
        :return: all their responsibilities: past, current and future
        """
        return await self._get_dao().find(ResponsibilityCriteria(person_uid=person_uid))

    async def get_responsibilities_in_organization(
            self, organization_uid: str) -> list[Responsibility]:
        """
        :param organization_uid: uid of the organisation unit
        :return: all responsibilities which directly target it: past, current and future
        """
        return await self._get_dao().find(
            ResponsibilityCriteria(organization_uid=organization_uid))

    async def get_positions(self) -> list[ResponsibilityPosition]:
        """
        :return: the positions of the graph, ordered by code
        """
        return await self._get_position_dao().get_all()

    async def refresh_positions(self) -> dict[str, DAO.Status]:
        """
        Apply the configuration of positions to the graph

        :return: the status of each configured position, by code
        """
        return await self._get_position_dao().refresh(load_configured_positions())

    async def resolve_person(self, reference: AgentReference,
                             allow_external: bool = False) -> PersonSummary:
        """
        :param reference: uid or identifier; an identifier only matches internal persons
        :param allow_external: accept an external person designated by uid
        :return: the only person designated by the reference
        """
        return await self._resolve(
            "person", reference, PersonIdentifierType, self._get_person_dao(), allow_external)

    async def resolve_organization(self, reference: AgentReference,
                                   allow_external: bool = False) -> OrganizationUnitSummary:
        """
        :param reference: uid or identifier; an identifier only matches internal organisations
        :param allow_external: accept an external organisation designated by uid
        :return: the only organisation unit designated by the reference
        """
        return await self._resolve(
            "organisation", reference, OrganizationIdentifierType,
            self._get_organization_dao(), allow_external)

    @staticmethod
    # pylint: disable-next=too-many-arguments, too-many-positional-arguments
    async def _resolve(kind: str, reference: AgentReference,
                       identifier_types: Type[AgentIdentifierType],
                       dao: PersonDAO | OrganizationUnitDAO,
                       allow_external: bool) -> Summary:
        if reference.uid:
            summary = await dao.get_summary(reference.uid)
            matches = [summary] if summary else []
        else:
            identifier_type = identifier_types.from_str(reference.identifier_type)
            if identifier_type is None:
                raise ResponsibilityRefusedError(
                    f"Unknown {kind} identifier type: {reference.identifier_type}")
            matches = await dao.find_all_by_identifier(
                identifier_type, reference.identifier_value)
            allow_external = False
        if not matches:
            raise NotFoundError(f"No {kind} found for {reference}")
        accepted = [match for match in matches if allow_external or not match.external]
        if not accepted:
            raise ResponsibilityRefusedError(f"The {kind} {reference} is external")
        if len(accepted) > 1:
            uids = ", ".join(match.uid for match in accepted)
            raise ResponsibilityRefusedError(f"Several {kind}s match {reference}: {uids}")
        return accepted[0]

    async def _get_position(self, code: str) -> ResponsibilityPosition:
        for position in await self.get_positions():
            if position.code == code:
                return position
        raise NotFoundError(f"The position {code} does not exist")

    @staticmethod
    def _validated(**values) -> Responsibility:
        try:
            return Responsibility(**values)
        except ValidationError as error:
            reasons = "; ".join(
                item["msg"].removeprefix("Value error, ") for item in error.errors())
            raise ResponsibilityRefusedError(f"Invalid responsibility: {reasons}") from error

    @staticmethod
    def _check_applicability(responsibility: Responsibility) -> None:
        organization_type = responsibility.organization.generic_type
        if not responsibility.position.applies_to(organization_type):
            kind = organization_type.value if organization_type else "unknown"
            raise ResponsibilityRefusedError(
                f"The position {responsibility.position.code} does not apply to "
                f"{responsibility.organization.uid}, an organisation of type {kind}")

    @staticmethod
    def _updated_labels(current: list[Literal],
                        changes: ResponsibilityUpdate) -> list[Literal]:
        replaced = {label.language for label in changes.labels}
        removed = set(changes.removed_label_languages)
        if replaced & removed:
            raise ResponsibilityRefusedError(
                "The same label is both set and removed: "
                f"{', '.join(sorted(replaced & removed))}")
        missing = removed - {label.language for label in current}
        if missing:
            raise ResponsibilityRefusedError(
                f"No label to remove in: {', '.join(sorted(missing))}")
        kept = [label for label in current if label.language not in replaced | removed]
        return kept + changes.labels

    @staticmethod
    async def _signal_ends_updated(uid: str, operation: str, person_uid: str | None,
                                   organization_uid: str | None) -> None:
        """
        Publish an interactive `updated` event for both ends. A failure on one does not
        prevent the other from being sent.
        """
        signals: list[tuple[str, str | None, Callable[..., Awaitable[None]]]] = [
            ("people", person_uid, PeopleService().signal_person_updated),
            ("structures", organization_uid,
             OrganizationUnitService().signal_structure_updated),
        ]
        failures = []
        for command_group, end_uid, send in signals:
            if end_uid is None:
                continue
            try:
                await send(end_uid, mode=MessageMode.INTERACTIVE)
            except Exception as error:  # pylint: disable=broad-except
                logger.error("Error sending the updated event of {}: {}", end_uid, error)
                failures.append(f"{command_group} dispatch-event updated {end_uid}")
        if failures:
            raise ResponsibilityEventError(
                f"The responsibility {uid} was {operation}, but events could not be sent. "
                f"Send them again with: {'; '.join(failures)}")

    @staticmethod
    def _not_found(uid: str) -> NotFoundError:
        return NotFoundError(f"The responsibility {uid} is not found")

    @staticmethod
    def _dao_for(model: Type[BaseModel]) -> DAO:
        settings = get_app_settings()
        return AbstractDAOFactory().get_dao_factory(settings.graph_db).get_dao(model)

    def _get_dao(self) -> ResponsibilityDAO:
        return cast(ResponsibilityDAO, self._dao_for(Responsibility))

    def _get_position_dao(self) -> ResponsibilityPositionDAO:
        return cast(ResponsibilityPositionDAO, self._dao_for(ResponsibilityPosition))

    def _get_person_dao(self) -> PersonDAO:
        return cast(PersonDAO, self._dao_for(Person))

    def _get_organization_dao(self) -> OrganizationUnitDAO:
        return cast(OrganizationUnitDAO, self._dao_for(OrganizationBase))
