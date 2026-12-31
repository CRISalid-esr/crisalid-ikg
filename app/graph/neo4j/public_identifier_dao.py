from neo4j import AsyncManagedTransaction
from neo4j.exceptions import ConstraintError

from app.errors.conflict_error import ConflictError
from app.errors.database_error import handle_database_errors
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.utils import load_query
from app.models.public_identifiers.public_identifier import PublicIdentifier, \
    PublicIdentifierImport, PublicIdentifierLabel


class PublicIdentifierDAO(Neo4jDAO):
    """
    Data access object for the public identifiers of internal persons and organisation units
    """

    @handle_database_errors
    async def count_missing(self, label: PublicIdentifierLabel) -> int:
        """
        :param label: label of the nodes
        :return: number of internal nodes without public identifier
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_read(
                    self._count_transaction, "count_missing_public_ids", label=label.value)

    @handle_database_errors
    async def assign_missing(self, label: PublicIdentifierLabel, batch_size: int) -> int:
        """
        Give a public identifier to internal nodes that have none, in one transaction

        :param label: label of the nodes
        :param batch_size: maximum number of nodes to change
        :return: number of nodes changed
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_write(
                    self._count_transaction, "assign_missing_public_ids",
                    label=label.value, batch_size=batch_size)

    @handle_database_errors
    async def get_all(self, label: PublicIdentifierLabel) -> list[PublicIdentifier]:
        """
        :param label: label of the nodes
        :return: public identifiers of the internal nodes that have one
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_read(self._get_all_transaction, label)

    @handle_database_errors
    async def import_all(self, public_identifiers: list[PublicIdentifier],
                         replace: bool = False, dry_run: bool = False) -> PublicIdentifierImport:
        """
        Set public identifiers in one transaction: all accepted values are written, or none

        :param public_identifiers: values to set, each node and value being given once
        :param replace: overwrite different existing values
        :param dry_run: write nothing
        :return: what is done, or would be done, with each value
        :raises ConflictError: if a value is held by a node that the import does not write
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                try:
                    return await session.execute_write(
                        self._import_transaction, public_identifiers, replace, dry_run)
                except ConstraintError as error:
                    raise ConflictError(
                        "Nothing was imported: a public_id of the file is held by a node "
                        f"that the import does not change. {error.message}") from error

    @staticmethod
    async def _count_transaction(tx: AsyncManagedTransaction, query: str, **parameters) -> int:
        result = await tx.run(load_query(query), parameters)
        return (await result.single(strict=True))["count"]

    @staticmethod
    async def _get_all_transaction(tx: AsyncManagedTransaction,
                                   label: PublicIdentifierLabel) -> list[PublicIdentifier]:
        result = await tx.run(load_query("get_public_ids"), label=label.value)
        return [PublicIdentifier(**record.data()) async for record in result]

    @classmethod
    async def _import_transaction(cls, tx: AsyncManagedTransaction,
                                  public_identifiers: list[PublicIdentifier],
                                  replace: bool, dry_run: bool) -> PublicIdentifierImport:
        report = PublicIdentifierImport()
        for label in PublicIdentifierLabel:
            rows = [row for row in public_identifiers if row.label is label]
            result = await tx.run(load_query("get_public_id_states"),
                                  label=label.value, uids=[row.uid for row in rows])
            states = {record["uid"]: record.data() async for record in result}
            for row in rows:
                cls._sort_row(report, row, states.get(row.uid), replace)
        if not dry_run:
            await cls._write(tx, report.written)
        return report

    @staticmethod
    def _sort_row(report: PublicIdentifierImport, row: PublicIdentifier,
                  state: dict | None, replace: bool) -> None:
        if state is None:
            report.not_found.append(row)
        elif state["external"]:
            report.external.append(row)
        elif state["public_id"] == row.public_id:
            report.unchanged.append(row)
        elif state["public_id"] is not None and not replace:
            report.conflicts.append(row)
        else:
            report.written.append(row)

    @staticmethod
    async def _write(tx: AsyncManagedTransaction, rows: list[PublicIdentifier]) -> None:
        for label in PublicIdentifierLabel:
            public_ids = {row.uid: row.public_id for row in rows if row.label is label}
            # Exchanged values would otherwise break the uniqueness constraint
            result = await tx.run(load_query("remove_public_ids"),
                                  label=label.value, uids=list(public_ids))
            await result.consume()
            result = await tx.run(load_query("set_public_ids"),
                                  label=label.value, public_ids=public_ids)
            await result.consume()
