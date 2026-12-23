from loguru import logger

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.neo4j_dao import Neo4jDAO
from app.graph.neo4j.project_dao import ProjectDAO
from app.models.projects.project_event import ProjectNodeMessage, ProjectsEvent
from app.services.projects.project_agent_resolver import ProjectAgentResolver
from app.signals import (project_created, project_updated, project_unchanged, project_deleted,
                         literal_updated)


class ProjectService:
    """
    Write research projects received as projects_event messages into the graph.
    """

    async def upsert_project(self, event: ProjectsEvent) -> Neo4jDAO.Status:
        """
        Bring the project subgraph to the state carried by the message, whatever its
        event type (created, updated or unchanged).

        1. skip the message if its hash equals the one stored on the project
        2. resolve the embedded agents
        3. write the owned subgraph in one transaction
        4. store the hash, unless an agent was skipped (the next message is then
           processed in full and the missing link retried)
        5. signal what happened in the graph

        :param event: validated projects_event
        :return: CREATED, UPDATED or UNCHANGED
        """
        project: ProjectNodeMessage = event.data
        dao = self._get_project_dao()
        message_hash = event.data_hash()
        if await dao.get_message_hash(project.uid) == message_hash:
            logger.debug("Project {} unchanged since the last message", project.uid)
            await project_unchanged.send_async(self, project_uid=project.uid)
            return Neo4jDAO.Status.UNCHANGED

        resolver = ProjectAgentResolver(project.uid)
        agents = await resolver.resolve_project(project)
        if resolver.skipped:
            logger.warning("Project {} written with skipped agents: "
                           "it will be processed again with the next message", project.uid)
        status = await dao.write_project(
            project, agents, message_hash=None if resolver.skipped else message_hash)

        if status == Neo4jDAO.Status.CREATED:
            await project_created.send_async(self, project_uid=project.uid)
        else:
            await project_updated.send_async(self, project_uid=project.uid)
        await literal_updated.send_async(self)
        return status

    async def delete_project(self, project_uid: str) -> Neo4jDAO.Status:
        """
        Delete a project and its owned subgraph. Shared agents are kept.

        :param project_uid: uid of the top-level project
        :return: DELETED, or UNCHANGED if the project was not in the graph
        """
        deleted = await self._get_project_dao().delete_project(project_uid)
        if not deleted:
            logger.info("Project {} to delete is not in the graph", project_uid)
            await project_unchanged.send_async(self, project_uid=project_uid)
            return Neo4jDAO.Status.UNCHANGED
        await project_deleted.send_async(self, project_uid=project_uid)
        return Neo4jDAO.Status.DELETED

    @staticmethod
    def _get_project_dao() -> ProjectDAO:
        factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
        return factory.get_dao(ProjectNodeMessage)
