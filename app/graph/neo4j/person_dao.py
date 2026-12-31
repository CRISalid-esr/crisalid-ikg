import re
from typing import Tuple, NamedTuple

from loguru import logger
from neo4j import AsyncSession, AsyncManagedTransaction
from neo4j.exceptions import ConstraintError, ClientError, Neo4jError, DatabaseError

from app.config import get_app_settings
from app.errors.conflict_error import ConflictError
from app.errors.database_error import handle_database_errors
from app.errors.not_found_error import NotFoundError
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.utils import load_query
from app.models.agent_identifiers import PersonIdentifier
from app.models.lookups.agent_summaries import PersonSummary
from app.models.employments import Employment
from app.models.identifier_types import PersonIdentifierType
from app.models.memberships import Membership
from app.models.people import Person
from app.models.people_names import PersonName
from app.models.positions import Position
from app.services.identifiers.identifier_service import AgentIdentifierService
from app.services.identifiers.person_identifier_policy import IdentifierSource, \
    IdentifierLink, IdentifierOwner, IdentifierAction, IdentifierActionKind, \
    decide_identifier_action


class PersonDAO(Neo4jDAO):
    """
    Data access object for people and the neo4j database
    """

    class UpdateStatus(NamedTuple):
        """
        Update status details
        """
        identifiers_changed: bool
        names_changed: bool
        memberships_changed: bool

    class IdentifierUpdate(NamedTuple):
        """
        Outcome of a single identifier change requested by a user (SoVisu+)
        """
        action: IdentifierAction
        changed: bool

    @handle_database_errors
    async def get(self, person_uid: str) -> Person | None:
        """
        Get a person from the graph database

        :param person_uid: person uid
        :return: person object
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.read_transaction(self._get_person_by_uid, person_uid)

    @handle_database_errors
    async def create(self, person: Person) -> Tuple[str, Neo4jDAO.Status, UpdateStatus | None]:
        """
        Create  a person in the graph database

        :param person: person object
        :return: person uid and operation status
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.write_transaction(self._create_person_transaction, person)
        return person.uid, PersonDAO.Status.CREATED, None

    @handle_database_errors
    async def update(self, person: Person) -> Tuple[str, Neo4jDAO.Status, UpdateStatus | None]:
        """
        Update a person in the graph database

        :param person: person object
        :return: person uid, operation status and update status details
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                update_status = await session.write_transaction(self._update_person_transaction,
                                                                person)
        return person.uid, PersonDAO.Status.UPDATED, update_status

    @handle_database_errors
    async def create_or_update(self, person: Person) -> Tuple[
        str, Neo4jDAO.Status, UpdateStatus | None]:
        """
        Create or update a person in the graph database

        :param person: person object
        :return: person uid, operation status and update status details
        """
        status = None
        update_status = None
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                try:
                    await session.write_transaction(self._create_person_transaction, person)
                    status = self.Status.CREATED
                except ConflictError:
                    update_status = await session.write_transaction(self._update_person_transaction,
                                                                    person)
                    status = self.Status.UPDATED
        return person.uid, status, update_status

    @handle_database_errors
    async def find(self, person: Person) -> Person | None:
        """
        Find a person by one of its identifiers
        taking identifiers in the order defined in the settings
        :param person: person object
        :return: person object
        """
        settings = get_app_settings()
        identifier_order = settings.person_identifier_order
        for identifier_type in identifier_order:
            identifier = next((identifier for identifier in person.identifiers
                               if identifier.type == identifier_type), None)
            if identifier:
                found_person = await self.find_by_identifier(identifier.type, identifier.value)
                if found_person:
                    return found_person
        return None

    @handle_database_errors
    async def find_by_identifier(self, identifier_type: PersonIdentifierType,
                                 identifier_value: str) -> Person | None:
        """
        Find a person by an identifier

        :param identifier_type: identifier type
        :param identifier_value: identifier value
        :return: person object or None
        """
        # pylint: disable=duplicate-code
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                async with await session.begin_transaction() as tx:
                    result = await tx.run(
                        load_query("find_person_by_identifier"),
                        identifier_type=identifier_type.value,
                        identifier_value=identifier_value
                    )
                    record = await result.single()
                    if record is not None:
                        return PersonDAO._hydrate(record)
                    return None

    @handle_database_errors
    async def find_all_by_identifier(self, identifier_type: PersonIdentifierType,
                                     identifier_value: str) -> list[PersonSummary]:
        """
        Find every person, internal or external, having an identifier

        :param identifier_type: identifier type
        :param identifier_value: identifier value
        :return: summaries of the matching persons
        """
        return await self._find_summaries("find_person_uids_by_identifier",
                                          identifier_type=identifier_type.value,
                                          identifier_value=identifier_value)

    @handle_database_errors
    async def find_internal_by_name(self, name: str) -> list[PersonSummary]:
        """
        Find the internal persons whose display name, or a variant, has all words of a name

        :param name: free text
        :return: summaries of the matching persons, best matches first
        """
        # Lowercase, so that AND, OR and NOT are words and not operators
        words = [re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/<>=])', r"\\\1", word)
                 for word in name.lower().split()]
        if not words:
            return []
        return await self._find_summaries("find_internal_person_uids_by_name",
                                          query=" ".join(f"+{word}" for word in words))

    @handle_database_errors
    async def get_summary(self, uid: str) -> PersonSummary | None:
        """
        :param uid: person uid
        :return: summary of the person, or None if there is none
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                summaries = await session.execute_read(self._get_summaries_transaction, [uid])
                return summaries[0] if summaries else None

    async def _find_summaries(self, uids_query: str, **parameters) -> list[PersonSummary]:
        async def _transaction(tx: AsyncManagedTransaction) -> list[PersonSummary]:
            # run takes the Cypher text as its own `query` argument, hence the dictionary
            result = await tx.run(load_query(uids_query), parameters)
            uids = [record["uid"] async for record in result]
            return await self._get_summaries_transaction(tx, uids)

        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_read(_transaction)

    @staticmethod
    async def _get_summaries_transaction(tx: AsyncManagedTransaction,
                                         uids: list[str]) -> list[PersonSummary]:
        result = await tx.run(load_query("get_person_summaries"), uids=uids)
        return [PersonSummary(**record.data()) async for record in result]

    @handle_database_errors
    async def get_person_uid_by_source_person_uid(self, source_person_uid: str,
                                                  external: bool = True) -> str | None:
        """
        Fetch the UID of a person linked to a given SourcePerson.

        :param source_person_uid: UID of the SourcePerson.
        :param external: Whether to search for an external person (default: True).
        :return: UID of the Person or None if no match is found.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                result = await session.read_transaction(
                    self._get_person_uid_by_source_person_uid_transaction, source_person_uid,
                    external)
                return result

    async def get_all_uids(self, external: bool | None = None) -> list[str]:
        """
        Fetch all UIDs of people from the database.

        :return: A list of all person UIDs.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                async with await session.begin_transaction() as tx:
                    return await self._get_all_uids_transaction(tx, external)

    @staticmethod
    async def _get_all_uids_transaction(tx: AsyncManagedTransaction,
                                        external: bool | None = None) -> list[
        str]:
        if external is None:
            external_str = "all"
        else:
            external_str = "true" if external else "false"
        result = await tx.run(load_query("get_all_person_uids"), external=external_str)
        return [record["uid"] async for record in result]

    @staticmethod
    async def _get_person_uid_by_source_person_uid_transaction(tx: AsyncManagedTransaction,
                                                               source_person_uid: str,
                                                               external: bool) -> str | None:
        """
        Transaction to fetch the UID of a person linked to a given SourcePerson.

        :param tx: Neo4j transaction object.
        :param source_person_uid: UID of the SourcePerson.
        :param external: Whether to search for an external person.
        :return: UID of the Person or None if no match is found.
        """
        query = load_query("get_person_uid_by_source_person_uid")
        result = await tx.run(query, source_person_uid=source_person_uid, external=external)
        record = await result.single()
        return record["person_uid"] if record else None

    @classmethod
    async def _get_person_by_uid(cls, tx, person_uid: str) -> Person | None:
        result = await tx.run(
            load_query("get_person_by_uid"),
            person_uid=person_uid
        )
        record = await result.single()
        if record:
            return cls._hydrate(record)
        return None

    @staticmethod
    async def _person_exists(tx: AsyncManagedTransaction, person_uid: str) -> bool:
        result = await tx.run(
            load_query("person_exists"),
            person_uid=person_uid
        )
        record = await result.single()
        return record is not None

    @classmethod
    async def _create_person_transaction(cls, tx: AsyncManagedTransaction, person: Person) -> None:
        person.uid = person.uid or AgentIdentifierService.compute_uid_for(person)
        if not person.uid:
            raise ValueError(f"Unable to compute primary key for person {person}")
        person_exists = await PersonDAO._person_exists(tx, person.uid)
        if person_exists:
            raise ConflictError(f"Person with uid {person.uid} already exists")
        create_person_query = load_query("create_person")
        try:
            await tx.run(
                create_person_query,
                person_uid=person.uid,
                display_name=person.display_name,
                display_name_variants=person.display_name_variants,
                names=[name.model_dump() for name in person.names],
                external=person.external
            )
            await cls._apply_identifiers(tx, person.uid, person.identifiers,
                                         IdentifierSource.DIRECTORY, person.external)
        except ConstraintError as constraint_error:
            raise ConflictError(
                f"Schema constraint violation while creating person {person}") from constraint_error
        except ClientError as client_error:
            raise ValueError(
                f"Bad request error while creating person {person}") from client_error
        except Neo4jError as neo4j_error:
            raise DatabaseError(f"Database error while creating person {person}") from neo4j_error
        await cls._create_employments(person, tx)
        await cls._create_memberships(person, tx)

    @classmethod
    async def _update_person_transaction(cls, tx: AsyncSession,
                                         person: Person) -> UpdateStatus:
        person.uid = person.uid or AgentIdentifierService.compute_uid_for(
            person)
        if not person.uid:
            raise ValueError(f"Unable to compute primary key for person {person}")
        existing_person = await cls._get_person_by_uid(tx, person.uid)

        if existing_person is None:
            raise NotFoundError(f"Person with uid {person.uid} does not exist")
        update_person_query = load_query("update_person")
        await tx.run(
            update_person_query,
            person_uid=person.uid,
            display_name=person.display_name,
            display_name_variants=person.display_name_variants,
            external=person.external
        )
        await tx.run(load_query("delete_person_names"),
                     person_uid=person.uid)
        await tx.run(
            load_query("create_person_names"),
            person_uid=person.uid,
            names=[name.model_dump() for name in person.names]
        )
        # directory rules: add-only, never deletes nor overrides a confirmed identifier
        await cls._apply_identifiers(tx, person.uid, person.identifiers,
                                     IdentifierSource.DIRECTORY, person.external)
        stored_person = await cls._get_person_by_uid(tx, person.uid)
        identifiers_changed = AgentIdentifierService.identifier_values_differ(
            existing_person.identifiers,
            stored_person.identifiers
        )
        # update person memberships
        existing_memberships = existing_person.memberships
        incoming_memberships = person.memberships
        memberships_changed = not cls._memberships_are_identical(
            existing_memberships,
            incoming_memberships
        )
        if memberships_changed:
            await tx.run(
                load_query("delete_person_memberships"),
                person_uid=person.uid
            )
            await cls._create_memberships(person, tx)
        # update employments
        existing_employments = existing_person.employments
        incoming_employments = person.employments
        employments_changed = not cls._employments_are_identical(
            existing_employments,
            incoming_employments
        )
        if employments_changed:
            await tx.run(
                load_query("delete_person_employments"),
                person_uid=person.uid
            )
            await cls._create_employments(person, tx)
        return PersonDAO.UpdateStatus(
            identifiers_changed=identifiers_changed,
            names_changed=None,
            memberships_changed=memberships_changed
        )

    @classmethod
    async def _create_employments(cls, incoming_person: Person, tx):
        try:
            for employment in incoming_person.employments:
                create_employment_query = load_query("create_employment")
                try:
                    await tx.run(create_employment_query,
                                 person_uid=incoming_person.uid,
                                 institution_uid=employment.entity_uid,
                                 position=employment.position.code if employment.position else None)
                except ConstraintError as constraint_error:
                    raise ConflictError(
                        f"Schema constraint violation while creating employment "
                        f"for person {incoming_person} and institution {employment.entity_uid}"
                    ) from constraint_error
                except ClientError as client_error:
                    raise ValueError(
                        f"Bad request error while creating employment "
                        f"for person {incoming_person} and institution {employment.entity_uid}"
                    ) from client_error

        except Exception as e:
            logger.error(f"Error while creating employment for person {incoming_person}: {e}")
            raise e

    @classmethod
    async def _create_memberships(cls, incoming_person: Person, tx):
        for membership in incoming_person.memberships:
            research_unit_uid = membership.entity_uid
            result = await tx.run(
                load_query("research_unit_exists_by_uid"),
                uid=research_unit_uid,
            )
            structure = await result.single()
            if not structure:
                logger.error(f"Research structure with uid {research_unit_uid} not found")
                continue
            create_membership_query = load_query("create_membership")
            try:
                await tx.run(create_membership_query,
                             person_uid=incoming_person.uid,
                             structure_uid=research_unit_uid)
            except ConstraintError as constraint_error:
                raise ConflictError(
                    f"Schema constraint violation while creating membership "
                    f"for person {incoming_person} and structure {research_unit_uid}"
                ) from constraint_error
            except ClientError as client_error:
                raise ValueError(
                    f"Bad request error while creating membership "
                    f"for person {incoming_person} and structure {research_unit_uid}"
                ) from client_error
            except Neo4jError as neo4j_error:
                raise DatabaseError(
                    f"Database error while creating membership "
                    f"for person {incoming_person} and structure {research_unit_uid}"
                ) from neo4j_error

    @staticmethod
    def _memberships_are_identical(existing_memberships: list[Membership],
                                   incoming_memberships: list[Membership]) -> bool:
        """
        Compare two lists of memberships to check identity
        :param existing_memberships:
        :param incoming_memberships:
        :return:
        """
        return sorted(existing_memberships, key=lambda x: str(x.entity_uid)) == sorted(
            incoming_memberships, key=lambda x: str(x.entity_uid))

    @staticmethod
    def _employments_are_identical(existing_employments: list[Employment],
                                   incoming_employments: list[Employment]) -> bool:
        """
        Compare two lists of employments to check identity
        :param existing_employments:
        :param incoming_employments:
        :return:
        """
        return (sorted(
            existing_employments,
            key=lambda x: (x.entity_uid, x.position.code if x.position else None)) ==
                sorted(
                    incoming_employments,
                    key=lambda x: (x.entity_uid, x.position.code if x.position else None)))

    @handle_database_errors
    async def find_by_identifiers(self, identifiers: list[dict]) -> str | None:
        """
        Find the UID of the first Person with one of the provided identifiers.

        :param identifiers: List of dictionaries with 'type' and 'value'.
        :return: UID of the first matched Person or None if no match is found.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.read_transaction(self._find_by_identifiers_transaction,
                                                      identifiers)

    @staticmethod
    async def _find_by_identifiers_transaction(
            tx: AsyncManagedTransaction, identifiers: list[dict]
    ) -> str | None:
        """
        Transaction to find the UID of the first Person matching any identifier.

        :param tx: Neo4j transaction object.
        :param identifiers: List of dictionaries with 'type' and 'value'.
        :return: UID of the first matched Person or None.
        """
        query = load_query("find_person_by_identifiers")
        result = await tx.run(query, identifiers=identifiers)
        record = await result.single()
        return record["uid"] if record else None

    async def find_candidates_by_identifiers(self, identifiers: list[dict]) -> list[dict]:
        """
        Find every Person matching any of the provided identifiers, either through their
        AgentIdentifiers (internal people) or through their source people's
        SourcePersonIdentifiers (external people).

        Unlike :meth:`find_by_identifiers` (AgentIdentifier-only, first match), this returns
        all candidates together with the identifier that matched, so the caller can
        disambiguate between several persons and discard inconsistent identifiers.

        :param identifiers: List of dictionaries with 'type' and 'value'.
        :return: list of dicts with keys id_type, id_value, person_uid, external, display_name,
            via ('agent' when matched through an AgentIdentifier, 'source' when matched through a
            SourcePersonIdentifier).
        """
        if not identifiers:
            return []
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.read_transaction(
                    self._find_candidates_by_identifiers_transaction, identifiers)

    @staticmethod
    async def _find_candidates_by_identifiers_transaction(
            tx: AsyncManagedTransaction, identifiers: list[dict]
    ) -> list[dict]:
        """
        Transaction backing :meth:`find_candidates_by_identifiers`.
        """
        query = load_query("find_person_candidates_by_identifiers")
        result = await tx.run(query, identifiers=identifiers)
        return await result.data()

    async def add_person_identifiers(self, person_uid: str, identifiers: list[dict]) -> None:
        """
        Add AgentIdentifiers to an existing person without touching its names or other
        identifiers (MERGE-based, idempotent). Identifiers already active on another person
        are skipped.

        :param person_uid: UID of the person.
        :param identifiers: List of dictionaries with 'type' and 'value'.
        """
        if not identifiers:
            return
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.write_transaction(
                    self._add_person_identifiers_transaction, person_uid, identifiers)

    @staticmethod
    async def _add_person_identifiers_transaction(
            tx: AsyncManagedTransaction, person_uid: str, identifiers: list[dict]
    ) -> None:
        """
        Transaction backing :meth:`add_person_identifiers`.
        """
        owners = await PersonDAO._get_active_identifier_owners(tx, person_uid, identifiers)
        free_identifiers = []
        for identifier in identifiers:
            holders = owners.get((identifier["type"], identifier["value"]))
            if holders:
                logger.info(
                    "Identifier {}={} not linked to person {}: already active on {}",
                    identifier["type"], identifier["value"], person_uid,
                    ", ".join(sorted(holder.uid for holder in holders)))
                continue
            free_identifiers.append(identifier)
        if not free_identifiers:
            return
        query = load_query("create_person_identifiers")
        await tx.run(query, person_uid=person_uid, identifiers=free_identifiers)

    async def find_external_internal_shared_identifiers(self) -> list[dict]:
        """
        Find every AgentIdentifier shared between an external and an internal person.

        :return: list of dicts with keys external_uid, external_display_name, id_type, id_value,
            internal_uid, internal_display_name (one row per shared identifier / internal owner).
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                result = await session.run(
                    load_query("find_external_internal_shared_identifiers"))
                return await result.data()

    async def detach_external_shared_identifiers(self) -> int:
        """
        Detach, from external persons, every HAS_IDENTIFIER edge whose AgentIdentifier is also
        owned by an internal person. The AgentIdentifier node and the external Person are left
        intact.

        :return: number of HAS_IDENTIFIER relationships detached.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.write_transaction(
                    self._detach_external_shared_identifiers_transaction)

    @staticmethod
    async def _detach_external_shared_identifiers_transaction(
            tx: AsyncManagedTransaction
    ) -> int:
        """
        Transaction backing :meth:`detach_external_shared_identifiers`.
        """
        result = await tx.run(load_query("detach_external_shared_identifiers"))
        record = await result.single()
        return record["detached"] if record else 0

    @handle_database_errors
    async def add_person_identifier_from_user(self, person_uid: str,
                                              identifier: PersonIdentifier) -> IdentifierUpdate:
        """
        Add an identifier requested by a user (SoVisu+), applying the user rules: a canceled
        relationship of the same type is re-used, an unconfirmed or validated-only identifier
        is overridden, an authenticated one is never modified, a value active on another
        internal person is refused and taken over from an external person.

        :param person_uid: UID of the person
        :param identifier: identifier to add, carrying the flags to set
        :return: the applied action and whether the stored identifiers changed
        :raises ValueError: when the add is refused
        :raises NotFoundError: when the person does not exist
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.write_transaction(
                    self._add_person_identifier_from_user_transaction, person_uid, identifier)

    @classmethod
    async def _add_person_identifier_from_user_transaction(
            cls, tx: AsyncManagedTransaction, person_uid: str,
            identifier: PersonIdentifier) -> IdentifierUpdate:
        person = await cls._get_person_by_uid(tx, person_uid)
        if person is None:
            raise NotFoundError(f"Person with uid {person_uid} does not exist")
        links = await cls._get_identifier_links(tx, person_uid)
        action, changed = await cls._apply_identifier(tx, person_uid, identifier,
                                                      IdentifierSource.USER, person.external,
                                                      links)
        return PersonDAO.IdentifierUpdate(action=action, changed=changed)

    @handle_database_errors
    async def confirm_person_identifier(self, person_uid: str,
                                        identifier: PersonIdentifier) -> bool:
        """
        Confirm (validate / authenticate) an active identifier of a person without changing
        its value. Flags are only upgraded.

        :param person_uid: UID of the person
        :param identifier: identifier carrying the value to confirm and the flags to set
        :return: True if the stored flags changed
        :raises ValueError: when the person has no active identifier with that value
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.write_transaction(
                    self._confirm_person_identifier_transaction, person_uid, identifier)

    @classmethod
    async def _confirm_person_identifier_transaction(
            cls, tx: AsyncManagedTransaction, person_uid: str,
            identifier: PersonIdentifier) -> bool:
        links = await cls._get_identifier_links(tx, person_uid)
        id_type = identifier.type.value
        active = next((link for link in links
                       if link.type == id_type and link.active), None)
        if active is None:
            raise ValueError(
                f"Person {person_uid} has no {id_type} identifier to confirm."
            )
        if active.value != identifier.value:
            raise ValueError(
                f"Existing {id_type} ({active.value}) and received ({identifier.value}) "
                f"do not match for person {person_uid}: value changes require remove + add."
            )
        return await cls._confirm_identifier(tx, person_uid, identifier, active)

    @handle_database_errors
    async def cancel_person_identifier(self, person_uid: str,
                                       identifier_type: str, identifier_value: str) -> None:
        """
        Cancel (soft-delete) an identifier of a person: the HAS_IDENTIFIER relationship is
        kept with canceled = true, so that the directory does not link it back, and the node
        loses its validated flag. Authenticated identifiers cannot be canceled.

        :param person_uid: UID of the person.
        :param identifier_type: identifier type (enum string value).
        :param identifier_value: identifier value.
        :raises ValueError: when there is no such active identifier or it is authenticated
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.write_transaction(
                    self._cancel_person_identifier_transaction,
                    person_uid, identifier_type, identifier_value)

    @classmethod
    async def _cancel_person_identifier_transaction(
            cls, tx: AsyncManagedTransaction,
            person_uid: str, identifier_type: str, identifier_value: str
    ) -> None:
        links = await cls._get_identifier_links(tx, person_uid)
        active = next((link for link in links
                       if link.type == identifier_type and link.value == identifier_value
                       and link.active), None)
        if active is None:
            raise ValueError(
                f"Person {person_uid} has no {identifier_type} identifier "
                f"with value {identifier_value}: nothing to remove."
            )
        if active.authenticated:
            raise ValueError(
                f"Identifier {identifier_type}={identifier_value} of person {person_uid} "
                f"is authenticated and cannot be removed."
            )
        result = await tx.run(load_query("cancel_person_identifier"),
                              person_uid=person_uid,
                              identifier_type=identifier_type,
                              identifier_value=identifier_value)
        if await result.single() is None:
            raise ValueError(
                f"Identifier {identifier_type}={identifier_value} could not be removed "
                f"for person {person_uid}."
            )

    @classmethod
    async def _apply_identifiers(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            cls, tx: AsyncManagedTransaction, person_uid: str,
                                 identifiers: list[PersonIdentifier],
                                 source: IdentifierSource, person_external: bool) -> None:
        """
        Apply the ownership rules of the given source to each incoming identifier.
        """
        links = await cls._get_identifier_links(tx, person_uid)
        for identifier in identifiers:
            await cls._apply_identifier(tx, person_uid, identifier, source,
                                        person_external, links)

    @classmethod
    async def _apply_identifier(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            cls, tx: AsyncManagedTransaction, person_uid: str,
                                identifier: PersonIdentifier, source: IdentifierSource,
                                person_external: bool,
                                links: list[IdentifierLink]) -> tuple[IdentifierAction, bool]:
        """
        Decide and execute the action for one incoming identifier.

        :return: the action and whether the stored identifiers changed
        """
        id_type = identifier.type.value
        owners = await cls._get_active_identifier_owners(
            tx, person_uid, [{"type": id_type, "value": identifier.value}])
        action = decide_identifier_action(
            source, identifier.value,
            [link for link in links if link.type == id_type],
            owners.get((id_type, identifier.value), []),
            person_external)
        if action.kind is IdentifierActionKind.REFUSE:
            raise ValueError(
                f"{id_type} identifier {identifier.value} refused for person {person_uid}: "
                f"{action.reason}"
            )
        if action.kind is IdentifierActionKind.IGNORE:
            logger.info("{} identifier {}={} ignored for person {}: {}", source.value,
                        id_type, identifier.value, person_uid, action.reason)
            return action, False
        if action.kind is IdentifierActionKind.KEEP:
            return action, False
        if action.kind is IdentifierActionKind.CONFIRM:
            active = next(link for link in links
                          if link.type == id_type and link.value == identifier.value
                          and link.active)
            return action, await cls._confirm_identifier(tx, person_uid, identifier, active)
        await tx.run(load_query("activate_person_identifier"),
                     person_uid=person_uid,
                     identifier=identifier.dict(),
                     previous_value=action.previous_value)
        logger.debug("{} identifier {}={} {} for person {}", source.value, id_type,
                     identifier.value, action.kind.value, person_uid)
        if action.detach_external_owners:
            result = await tx.run(load_query("detach_external_identifier_owner"),
                                  identifier_type=id_type,
                                  identifier_value=identifier.value)
            record = await result.single()
            logger.info("Detached {} external HAS_IDENTIFIER edge(s) for identifier {}={} "
                        "now owned by person {}",
                        record["detached"] if record else 0, id_type, identifier.value,
                        person_uid)
        links[:] = await cls._get_identifier_links(tx, person_uid)
        return action, True

    @staticmethod
    async def _confirm_identifier(tx: AsyncManagedTransaction, person_uid: str,
                                  identifier: PersonIdentifier,
                                  active: IdentifierLink) -> bool:
        """
        Upgrade the flags of an active identifier; return True if they changed.
        """
        result = await tx.run(load_query("confirm_person_identifier"),
                              person_uid=person_uid,
                              identifier=identifier.dict())
        record = await result.single()
        if record is None:
            return False
        before = PersonIdentifier(type=identifier.type, value=identifier.value,
                                  validated=active.validated,
                                  authenticated=active.authenticated,
                                  authentication_date=active.authentication_date)
        after = PersonIdentifier(type=identifier.type, value=identifier.value,
                                 validated=record["validated"],
                                 authenticated=record["authenticated"],
                                 authentication_date=record["authentication_date"])
        return before != after

    @staticmethod
    async def _get_identifier_links(tx: AsyncManagedTransaction,
                                    person_uid: str) -> list[IdentifierLink]:
        """
        Every HAS_IDENTIFIER relationship of a person, active and canceled.
        """
        result = await tx.run(load_query("get_person_identifier_links"), person_uid=person_uid)
        links = []
        async for record in result:
            links.append(IdentifierLink(type=record["type"], value=record["value"],
                                        canceled=record["canceled"],
                                        validated=record["validated"],
                                        authenticated=record["authenticated"],
                                        authentication_date=record["authentication_date"]))
        return links

    @staticmethod
    async def _get_active_identifier_owners(
            tx: AsyncManagedTransaction, person_uid: str, identifiers: list[dict]
    ) -> dict[tuple[str, str], list[IdentifierOwner]]:
        """
        Other persons holding the given identifiers through an active relationship.
        """
        owners: dict[tuple[str, str], list[IdentifierOwner]] = {}
        if not identifiers:
            return owners
        result = await tx.run(load_query("get_active_identifier_owners"),
                              person_uid=person_uid,
                              identifiers=[{"type": identifier["type"],
                                            "value": identifier["value"]}
                                           for identifier in identifiers])
        async for record in result:
            owners.setdefault((record["type"], record["value"]), []).append(
                IdentifierOwner(uid=record["owner_uid"], external=record["external"]))
        return owners

    async def detach_external_identifier_owner(self, identifier_type: str,
                                               identifier_value: str) -> int:
        """
        Detach, from external persons, the HAS_IDENTIFIER edge to the AgentIdentifier with
        the given (type, value) when an internal person also owns it. The AgentIdentifier
        node and the external Person are left intact.

        :param identifier_type: identifier type (enum string value).
        :param identifier_value: identifier value.
        :return: number of HAS_IDENTIFIER relationships detached.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.write_transaction(
                    self._detach_external_identifier_owner_transaction,
                    identifier_type, identifier_value)

    @staticmethod
    async def _detach_external_identifier_owner_transaction(
            tx: AsyncManagedTransaction,
            identifier_type: str, identifier_value: str
    ) -> int:
        """
        Transaction backing :meth:`detach_external_identifier_owner`.
        """
        result = await tx.run(load_query("detach_external_identifier_owner"),
                              identifier_type=identifier_type,
                              identifier_value=identifier_value)
        record = await result.single()
        return record["detached"] if record else 0

    @staticmethod
    def _hydrate(record) -> Person:
        person_data = record["person"]
        names_data = record["names"]
        identifiers_data = record["identifiers"]
        memberships_data = record["memberships"]
        employments_data = record["employments"]
        names = [PersonName(**name) for name in names_data]
        identifiers = [PersonIdentifier(**identifier)
                       for identifier in identifiers_data]
        memberships = []
        for membership_data in memberships_data:
            research_unit = membership_data["research_unit"]
            if research_unit is None:
                continue
            memberships.append(
                Membership(
                    entity_uid=membership_data["research_unit"]['uid']
                )
            )
        employments = []
        for employment_data in employments_data:
            employments.append(
                Employment(
                    entity_uid=employment_data["institution"]['uid'],
                    position=Position(
                        code=employment_data['position']['position_code'],
                    ) if employment_data['position'] else None
                )
            )
        person = Person(
            uid=person_data["uid"],
            display_name=person_data.get("display_name"),
            display_name_variants=person_data.get("display_name_variants") or [],
            external=person_data.get("external", False),
            identifiers=identifiers,
            names=names,
            memberships=memberships,
            employments=employments
        )
        return person

    @handle_database_errors
    async def merge_people(self, person_to_keep_uid: str, person_to_merge_uid: str) -> None:
        """
        Merge one person into another, transferring relationships and deleting the redundant person.

        :param person_to_keep_uid: UID of the person to keep.
        :param person_to_merge_uid: UID of the person to delete.
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.write_transaction(
                    self._merge_people_transaction,
                    person_to_keep_uid,
                    person_to_merge_uid
                )

    @staticmethod
    async def _merge_people_transaction(tx: AsyncManagedTransaction, person_to_keep_uid: str,
                                        person_to_merge_uid: str) -> None:
        """
        Transaction to merge one person into another.

        :param tx: Neo4j transaction object.
        :param person_to_keep_uid: UID of the person to keep.
        :param person_to_merge_uid: UID of the person to delete.
        """
        query = load_query("merge_external_people")
        await tx.run(query, person_to_keep_uid=person_to_keep_uid,
                     person_to_merge_uid=person_to_merge_uid)
