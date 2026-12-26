from typing import NamedTuple, Optional

from neo4j import AsyncManagedTransaction

from app.errors.database_error import handle_database_errors
from app.errors.not_found_error import NotFoundError
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.utils import load_query
from app.models.lookups.responsibility_criteria import ResponsibilityCriteria
from app.models.responsibilities import Responsibility


class ResponsibilityDAO(Neo4jDAO):
    """
    Data access object for responsibilities. Persons, organisation units, positions and
    literals are only linked, never written or deleted.
    """

    class Ends(NamedTuple):
        """Uids of the person and organisation a responsibility linked"""
        person_uid: Optional[str]
        organization_uid: Optional[str]

    @handle_database_errors
    async def create(self, responsibility: Responsibility) -> None:
        """
        :param responsibility: responsibility to create; its timestamps are set by the graph
        :raises NotFoundError: if the person, organisation or position does not exist
        """
        await self._write("create_responsibility",
                          "The person, organisation or position does not exist",
                          person_uid=responsibility.person.uid,
                          organization_uid=responsibility.organization.uid,
                          source=responsibility.source,
                          **self._modifiable_parameters(responsibility))

    @handle_database_errors
    async def update(self, responsibility: Responsibility) -> None:
        """
        Write the position, dates and labels of an existing responsibility

        :param responsibility: responsibility in its new state
        :raises NotFoundError: if the responsibility or the position does not exist
        """
        await self._write("update_responsibility",
                          f"Responsibility {responsibility.uid} or its position does not exist",
                          **self._modifiable_parameters(responsibility))

    @handle_database_errors
    async def delete(self, uid: str) -> Ends | None:
        """
        :param uid: uid of the responsibility
        :return: the uids of both ends, or None if the responsibility does not exist
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_write(self._delete_transaction, uid)

    @handle_database_errors
    async def get(self, uid: str) -> Responsibility | None:
        """
        :param uid: uid of the responsibility
        :return: the responsibility, or None if it does not exist
        """
        found = await self.find(ResponsibilityCriteria(uid=uid))
        return found[0] if found else None

    @handle_database_errors
    async def find(self, criteria: ResponsibilityCriteria) -> list[Responsibility]:
        """
        :param criteria: search criteria
        :return: the responsibilities matching all criteria
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_read(self._find_transaction, criteria)

    @classmethod
    async def _write(cls, query_name: str, not_found_message: str, **parameters) -> None:
        async def _transaction(tx: AsyncManagedTransaction) -> None:
            result = await tx.run(load_query(query_name), **parameters)
            if await result.single() is None:
                raise NotFoundError(not_found_message)

        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.execute_write(_transaction)

    @classmethod
    async def _delete_transaction(cls, tx: AsyncManagedTransaction, uid: str) -> Ends | None:
        result = await tx.run(load_query("delete_responsibility"), uid=uid)
        record = await result.single()
        return cls.Ends(**record.data()) if record else None

    @classmethod
    async def _find_transaction(cls, tx: AsyncManagedTransaction,
                                criteria: ResponsibilityCriteria) -> list[Responsibility]:
        parameters = criteria.model_dump()
        for key in ("organization_label", "generic_code", "category"):
            parameters[key] = parameters[key].value if parameters[key] else None
        result = await tx.run(load_query("find_responsibilities"), **parameters)
        return [cls._hydrate(record) async for record in result]

    @staticmethod
    def _modifiable_parameters(responsibility: Responsibility) -> dict:
        return {
            "uid": responsibility.uid,
            "position_code": responsibility.position.code,
            "start_date": responsibility.start_date,
            "end_date": responsibility.end_date,
            "labels": [label.model_dump() for label in responsibility.labels],
        }

    @staticmethod
    def _hydrate(record) -> Responsibility:
        properties = {
            key: value.to_native() if hasattr(value, "to_native") else value
            for key, value in record["responsibility"].items()
        }
        return Responsibility(
            **properties,
            person=record["person"],
            organization=record["organization"],
            position=record["position"],
            labels=record["labels"],
        )
