from neo4j import AsyncManagedTransaction

from app.errors.database_error import handle_database_errors
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.utils import load_query
from app.models.literal import Literal
from app.models.projects.project_agents import ResolvedAgent
from app.models.projects.project_event import ProjectNodeMessage, FundingMessage
from app.models.text_literal import TextLiteral

OwnedUids = dict[str, list[str]]

_OWNED_KEYS = ("project_uids", "contribution_uids", "funding_uids", "application_uids")

_DESCRIPTION_KINDS = ("public", "internal", "generated")


class ProjectDAO(Neo4jDAO):
    """
    Data access object for research projects (projects, work packages, tasks) and the
    entities they own: project contributions, fundings and funding applications.

    A project is written from the full state carried by a projects_event message:
    owned nodes are merged by uid, their relationships are rebuilt, and owned nodes
    absent from the message are deleted. Shared nodes (agents, literals, identifiers)
    are never deleted.
    """

    @handle_database_errors
    async def write_project(self,
                            project: ProjectNodeMessage,
                            agents: dict[str, ResolvedAgent],
                            message_hash: str | None = None) -> Neo4jDAO.Status:
        """
        Write a project and its owned subgraph in a single transaction.

        :param project: top-level project node of the message
        :param agents: resolved agents, keyed by the `oscar` key of the embedded agent;
                       an embedded agent missing from this mapping is skipped
        :param message_hash: hash stored on the top-level project (None removes it)
        :return: CREATED if the project was not in the graph, UPDATED otherwise
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_write(
                    self._write_project_transaction, project, agents, message_hash)

    @handle_database_errors
    async def delete_project(self, project_uid: str) -> bool:
        """
        Delete a project and its owned subgraph (parts, contributions, fundings,
        applications). Shared agents, literals and identifiers are kept.

        :param project_uid: uid of the top-level project
        :return: True if the project existed and was deleted, False otherwise
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                return await session.execute_write(
                    self._delete_project_transaction, project_uid)

    @handle_database_errors
    async def project_exists(self, project_uid: str) -> bool:
        """
        :param project_uid: project uid
        :return: True if a project node with this uid exists
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                result = await session.run(load_query("project_exists"),
                                           project_uid=project_uid)
                return await result.single() is not None

    @handle_database_errors
    async def get_message_hash(self, project_uid: str) -> str | None:
        """
        :param project_uid: uid of the top-level project
        :return: hash of the last message fully applied to the project, if any
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                result = await session.run(load_query("get_project_message_hash"),
                                           project_uid=project_uid)
                record = await result.single()
                return record["message_hash"] if record else None

    @handle_database_errors
    async def set_message_hash(self, project_uid: str, message_hash: str | None) -> None:
        """
        Store (or remove, with None) the message hash of a top-level project

        :param project_uid: uid of the top-level project
        :param message_hash: hash to store
        """
        async with Neo4jConnexion().get_driver() as driver:
            async with driver.session() as session:
                await session.run(load_query("set_project_message_hash"),
                                  project_uid=project_uid, message_hash=message_hash)

    @classmethod
    async def _write_project_transaction(cls,
                                         tx: AsyncManagedTransaction,
                                         project: ProjectNodeMessage,
                                         agents: dict[str, ResolvedAgent],
                                         message_hash: str | None) -> Neo4jDAO.Status:
        existing = await cls._get_owned_uids(tx, project.uid)
        existed = bool(existing["project_uids"])
        params = cls._build_parameters(project, agents)
        incoming = cls._owned_uids_of_parameters(params)

        await tx.run(load_query("delete_project_owned_relationships"),
                     **{key: sorted(set(existing[key]) | set(incoming[key]))
                        for key in _OWNED_KEYS})
        await tx.run(load_query("delete_project_owned_nodes"),
                     **{key: sorted(set(existing[key]) - set(incoming[key]))
                        for key in _OWNED_KEYS})

        await tx.run(load_query("merge_project_nodes"), nodes=params["nodes"])
        await tx.run(load_query("link_project_parts"), parts=params["parts"])
        await tx.run(load_query("merge_project_fundings"), fundings=params["fundings"])
        await tx.run(load_query("merge_project_contributions"),
                     contributions=params["contributions"])
        await tx.run(load_query("merge_project_agent_edges"), edges=params["edges"])
        await tx.run(load_query("set_project_message_hash"),
                     project_uid=project.uid, message_hash=message_hash)
        return cls.Status.UPDATED if existed else cls.Status.CREATED

    @classmethod
    async def _delete_project_transaction(cls, tx: AsyncManagedTransaction,
                                          project_uid: str) -> bool:
        existing = await cls._get_owned_uids(tx, project_uid)
        if not existing["project_uids"]:
            return False
        await tx.run(load_query("delete_project_owned_nodes"), **existing)
        return True

    @staticmethod
    async def _get_owned_uids(tx: AsyncManagedTransaction, project_uid: str) -> OwnedUids:
        result = await tx.run(load_query("get_project_owned_uids"), project_uid=project_uid)
        record = await result.single()
        if record is None:
            return {key: [] for key in _OWNED_KEYS}
        return {key: [uid for uid in record[key] if uid] for key in _OWNED_KEYS}

    @staticmethod
    def _owned_uids_of_parameters(params: dict) -> OwnedUids:
        return {
            "project_uids": [n["uid"] for n in params["nodes"]],
            "contribution_uids": [c["uid"] for c in params["contributions"]],
            "funding_uids": [f["uid"] for f in params["fundings"]],
            "application_uids": [f["application"]["uid"] for f in params["fundings"]],
        }

    @classmethod
    def _build_parameters(cls, project: ProjectNodeMessage,
                          agents: dict[str, ResolvedAgent]) -> dict:
        """
        Flatten the project tree into the parameter lists of the write queries.
        Contributions whose contributor is not in `agents` are left out, and so are
        the provider, addressee and requester edges of agents not in `agents`.
        """
        params: dict[str, list] = {
            "nodes": [], "parts": [], "fundings": [], "contributions": [], "edges": []}
        cls._collect_node(project, None, agents, params)
        return params

    @classmethod
    def _collect_node(cls, node: ProjectNodeMessage, parent_uid: str | None,
                      agents: dict[str, ResolvedAgent], params: dict) -> None:
        params["nodes"].append({
            "uid": node.uid,
            "kind": node.kind.value,
            "acronym": node.acronym,
            "code": node.code,
            "status": node.status.value if node.status else None,
            "start_date": node.start_date.isoformat() if node.start_date else None,
            "end_date": node.end_date.isoformat() if node.end_date else None,
            "names": [Literal(value=name.value, language=name.language).model_dump()
                      for name in node.names],
            "descriptions": cls._descriptions(node),
            "identifiers": [i.model_dump() for i in node.identifiers],
        })
        if parent_uid is not None:
            params["parts"].append({"uid": node.uid, "parent_uid": parent_uid})
        for funding in node.fundings:
            cls._collect_funding(funding, node.uid, agents, params)
        for contribution in node.contributions:
            agent = agents.get(contribution.contributor.oscar_key)
            if agent is None:
                continue
            params["contributions"].append({
                "uid": contribution.uid,
                "target_uid": node.uid,
                "role": contribution.role.value,
                "start_date": contribution.start_date.isoformat()
                if contribution.start_date else None,
                "end_date": contribution.end_date.isoformat()
                if contribution.end_date else None,
                "funding_uid": contribution.funding,
            })
            params["edges"].append(
                cls._edge(agent, "HAS_CONTRIBUTION", contribution.uid))
        for part in node.parts:
            cls._collect_node(part, node.uid, agents, params)

    @classmethod
    def _collect_funding(cls, funding: FundingMessage, node_uid: str,
                         agents: dict[str, ResolvedAgent], params: dict) -> None:
        application = funding.application
        amount = funding.monetary_amount
        params["fundings"].append({
            "uid": funding.uid,
            "node_uid": node_uid,
            "status": funding.status.value if funding.status else None,
            "start_date": funding.start_date.isoformat() if funding.start_date else None,
            "end_date": funding.end_date.isoformat() if funding.end_date else None,
            "monetary_amount_value": amount.value if amount else None,
            "monetary_amount_currency": amount.currency if amount else None,
            "identifiers": [i.model_dump() for i in funding.identifiers],
            "application": {
                "uid": application.uid,
                "status": application.status.value if application.status else None,
            },
        })
        for provider in funding.providers:
            agent = agents.get(provider.organisation.oscar_key)
            if agent is not None:
                params["edges"].append(
                    cls._edge(agent, "PROVIDES", funding.uid, provider.position.value))
        for addressee in application.addressees:
            agent = agents.get(addressee.organisation.oscar_key)
            if agent is not None:
                params["edges"].append(
                    cls._edge(agent, "IS_ADDRESSEE_OF", application.uid,
                              addressee.position.value))
        for requester in application.requesters:
            agent = agents.get(requester.agent.oscar_key)
            if agent is not None:
                params["edges"].append(
                    cls._edge(agent, "IS_REQUESTER_IN", application.uid,
                              requester.position.value))

    @staticmethod
    def _edge(agent: ResolvedAgent, relationship: str, target_uid: str,
              position: str | None = None) -> dict:
        return {
            "agent_uid": agent.uid,
            "agent_label": agent.label.value,
            "relationship": relationship,
            "target_uid": target_uid,
            "position": position,
        }

    @staticmethod
    def _descriptions(node: ProjectNodeMessage) -> list[dict]:
        descriptions = []
        for kind in _DESCRIPTION_KINDS:
            for literal in getattr(node, f"{kind}_description") or []:
                text = TextLiteral(value=literal.value, language=literal.language)
                descriptions.append({
                    "kind": kind,
                    "key": text.key,
                    "value": text.value,
                    "language": text.language,
                })
        return descriptions
