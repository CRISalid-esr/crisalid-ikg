from loguru import logger

from app.amqp.amqp_message_processor import AMQPMessageProcessor
from app.models.projects.project_event import ProjectEventType, ProjectsEventMessage
from app.services.projects.project_service import ProjectService


class AMQPProjectMessageProcessor(AMQPMessageProcessor):
    """
    Worker processing the projects_event messages of the directory bridge.

    created, updated and unchanged messages all bring the project to the state they
    carry; deleted messages delete the project's owned subgraph. A message that does not
    validate against the contract raises a ValueError, before anything is written, and
    ends in the dead-letter queue.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.service = ProjectService()

    async def _process_message(self, key: str, payload: str):
        json_payload = await self._read_message_json(payload)
        self._check_keys(json_payload, {
            "projects_event": ["type", "data"],
        })
        try:
            event = ProjectsEventMessage.model_validate(json_payload).projects_event
        except ValueError as e:
            logger.error("Invalid projects_event message with routing key {}: {}", key, e)
            raise e
        logger.debug("Processing {} event for project {}", event.type.value, event.data.uid)
        if event.type == ProjectEventType.DELETED:
            await self.service.delete_project(event.data.uid)
        else:
            await self.service.upsert_project(event)
