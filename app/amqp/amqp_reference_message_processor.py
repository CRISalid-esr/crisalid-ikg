from loguru import logger

from app.amqp.amqp_message_processor import AMQPMessageProcessor
from app.amqp.message_mode import MessageMode
from app.errors.conflict_error import ConflictError
from app.errors.database_error import DatabaseError
from app.errors.reference_owner_not_found_error import ReferenceOwnerNotFoundError
from app.models.agent_identifiers import PersonIdentifier
from app.models.identifier_types import PersonIdentifierType
from app.models.people import Person
from app.models.source_records import SourceRecord
from app.services.source_records.source_record_service import SourceRecordService


class AMQReferenceMessageProcessor(AMQPMessageProcessor):
    """
    Workers to process publication messages from AMQP interface
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.service = SourceRecordService()

    async def _process_message(self, key: str, payload: str):
        mode = MessageMode.INTERACTIVE if key.endswith(".interactive") else MessageMode.BATCH
        json_payload = await self._read_message_json(payload)
        logger.info(f"Processing message {json_payload}")
        self._check_keys(json_payload, {
            "reference_event": ["type", "enhanced", "reference"],
            "entity": [],
            "harvesting": ["identifier_used_type", "identifier_used_value"]
        })
        event_data = json_payload["reference_event"]
        person_data = json_payload["entity"]
        # force_recompute is set by the harvester on retrievals triggered by an identifier
        # addition: unchanged references must then be reprocessed like enhanced ones
        force_recompute = bool(json_payload["harvesting"].get("force_recompute", False))
        effective_event_type = (
            "updated"
            if event_data["type"] == "unchanged" and (event_data["enhanced"] or force_recompute)
            else event_data["type"]
        )
        # If the event type is not in settings.event_types_to_process, we skip processing
        if effective_event_type not in self.settings.event_types_to_process:
            logger.info(f"Event type {effective_event_type} not in settings, skipping processing")
            return
        identifier_used = self._parse_identifier_used(json_payload["harvesting"])
        if identifier_used is None:
            return
        reference_data = event_data["reference"]
        try:
            person = Person(**person_data | {'display_name': person_data['name']})
        except (ValueError, AttributeError) as e:
            logger.error(f"Error processing person data associated with incoming reference"
                         f" {person_data} : {e}")
            raise e
        try:
            source_record = SourceRecord(**reference_data)
        except (ValueError, AttributeError) as e:
            logger.error(f"Error processing source record data {reference_data} : {e}")
            raise e
        if effective_event_type in ["created"]:
            await self._create_source_record(source_record, person, identifier_used, mode=mode)
        elif effective_event_type in ["updated"]:
            await self._update_source_record(source_record, person, identifier_used, mode=mode)
        elif effective_event_type in ["unchanged"]:
            logger.debug(f"Source record {source_record.uid} is unchanged (not enhanced, "
                         f"no forced recompute), no action taken")

    @staticmethod
    def _parse_identifier_used(harvesting_data: dict) -> PersonIdentifier | None:
        identifier_used_type = PersonIdentifierType.from_str(
            harvesting_data["identifier_used_type"])
        if identifier_used_type is None:
            logger.error(
                f"Unknown identifier type '{harvesting_data['identifier_used_type']}'"
                f" in harvesting field, aborting message processing")
            return None
        return PersonIdentifier(
            type=identifier_used_type,
            value=harvesting_data["identifier_used_value"]
        )

    async def _create_source_record(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            self, source_record, person, identifier_used,
            mode: MessageMode = MessageMode.BATCH, first_attempt=True):
        try:
            if await self.service.source_record_exists(source_record.uid):
                logger.warning(f"Source record {source_record.uid} already exists in the database")
                if first_attempt:
                    logger.warning("The system will try to update it")
                    await self._update_source_record(source_record, person, identifier_used,
                                                     mode=mode, first_attempt=False)
                    return
                logger.opt(exception=True).error(
                    "Aborting update attempt for {} after failed create attempt",
                    source_record.uid,
                )
                return
            await self.service.create_source_record(source_record=source_record,
                                                    harvested_for=person,
                                                    identifier_used=identifier_used,
                                                    mode=mode)
        except ReferenceOwnerNotFoundError as e:
            logger.error(
                f"Reference owner {person} not found while trying to create source record"
                f"{source_record} : {e}")
            raise e
        except ConflictError as e:
            logger.warning(
                f"Identifier conflict while trying to create source record {source_record} : {e}")
            logger.opt(exception=True).error(
                "{} already exists in the database", source_record.uid
            )
        except DatabaseError as e:
            logger.error(
                f"Database error while trying to create source record {source_record} : {e}")
            raise e

    async def _update_source_record(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            self, source_record, person, identifier_used,
            mode: MessageMode = MessageMode.BATCH, first_attempt=True):
        try:
            if await self.service.source_record_exists(source_record.uid):
                await self.service.update_source_record(source_record=source_record,
                                                        harvested_for=person,
                                                        identifier_used=identifier_used,
                                                        mode=mode)
            else:
                logger.warning(f"Source record {source_record.uid} does not exist in the database")
                if first_attempt:
                    logger.warning("The system will try to create it")
                    await self._create_source_record(source_record, person, identifier_used,
                                                     mode=mode, first_attempt=False)
                else:
                    logger.opt(exception=True).error(
                        "Aborting create attempt for {} after failed update attempt",
                        source_record.uid,
                    )
        except ReferenceOwnerNotFoundError as e:
            logger.error(
                f"Reference owner {person} not found while trying to update source record"
                f" {source_record} : {e}")
            raise e
        except ConflictError as e:
            logger.error(
                f"Identifier conflict while trying to update source record {source_record} : {e}")
            raise e
        except DatabaseError as e:
            logger.error(
                f"Database error while trying to update source record {source_record} : {e}")
            raise e
