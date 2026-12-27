from neo4j import AsyncManagedTransaction

from app.errors.database_error import handle_database_errors
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.utils import load_query
from app.models.literal import Literal
from app.models.responsibility_positions import ResponsibilityPosition


class ResponsibilityPositionDAO(Neo4jDAO):
    """
    Data access object for the positions of responsibilities. Positions are written from the
    configuration and never deleted.
    """

    @handle_database_errors
    async def get_all(self) -> list[ResponsibilityPosition]:
        """
        :return: the positions of the graph, ordered by code
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_read(self._get_all_transaction)

    @handle_database_errors
    async def refresh(self, positions: list[ResponsibilityPosition]
                      ) -> dict[str, Neo4jDAO.Status]:
        """
        Create missing positions and align the labels of the others, in one transaction.
        Positions of the graph that are not given are left as they are.

        :param positions: configured positions
        :return: the status of each given position, by code: CREATED, UPDATED or UNCHANGED
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_write(self._refresh_transaction, positions)

    @staticmethod
    async def any_position_exists(tx: AsyncManagedTransaction) -> bool:
        """
        :param tx: Neo4j transaction
        :return: True if the graph has at least one position
        """
        result = await tx.run(load_query("responsibility_position_exists"))
        return await result.single() is not None

    @staticmethod
    async def merge_positions(tx: AsyncManagedTransaction,
                              positions: list[ResponsibilityPosition]) -> None:
        """
        Create or align positions within a transaction

        :param tx: Neo4j transaction
        :param positions: positions to write
        """
        result = await tx.run(load_query("merge_responsibility_positions"), positions=[
            {
                "code": position.code,
                "generic_code": position.generic_code.value,
                "local_code": position.local_code,
                "category": position.category.value,
                "labels": [label.model_dump() for label in position.labels],
            }
            for position in positions
        ])
        await result.consume()

    @staticmethod
    async def _get_all_transaction(tx: AsyncManagedTransaction) -> list[ResponsibilityPosition]:
        result = await tx.run(load_query("get_responsibility_positions"))
        return [ResponsibilityPosition(**record.data()) async for record in result]

    @classmethod
    async def _refresh_transaction(cls, tx: AsyncManagedTransaction,
                                   positions: list[ResponsibilityPosition]
                                   ) -> dict[str, Neo4jDAO.Status]:
        existing = {position.code: cls._label_set(position.labels)
                    for position in await cls._get_all_transaction(tx)}
        statuses = {}
        for position in positions:
            if position.code not in existing:
                statuses[position.code] = cls.Status.CREATED
            elif existing[position.code] != cls._label_set(position.labels):
                statuses[position.code] = cls.Status.UPDATED
            else:
                statuses[position.code] = cls.Status.UNCHANGED
        await cls.merge_positions(
            tx, [position for position in positions
                 if statuses[position.code] is not cls.Status.UNCHANGED])
        return statuses

    @staticmethod
    def _label_set(labels: list[Literal]) -> set[tuple[str, str]]:
        return {(label.language, label.value) for label in labels}
