# file: app/amqp/amqp_user_actions_message_processor.py

from datetime import datetime, timezone

from loguru import logger
from pydantic import ValidationError

from app.amqp.amqp_message_processor import AMQPMessageProcessor
from app.amqp.message_mode import MessageMode
from app.models.change import Change, ChangeStatus
from app.models.identifier_types import PersonIdentifierType
from app.services.changes.change_service import ChangeService
from app.services.people.people_service import PeopleService
from app.signals import change_failed


class AMQPUserActionsMessageProcessor(AMQPMessageProcessor):
    """
    Workers to process messages about user actions from AMQP interface
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.change_service = ChangeService()

    async def _process_message(self, key: str, payload: str):
        json_payload = await self._read_message_json(payload)
        logger.debug(f"Processing user action message: {json_payload}")

        self._check_keys(json_payload, {
            # "id": None,
            "actionType": None,
            "parameters": None,
            "path": None,
            "personUid": None,
            "targetType": None,
            "targetUid": None,
            "timestamp": None,
            "application": None,  # make sure 'clientApp' is present to build the UID
        })
        if await self._check_registration_need(json_payload):
            await self._process_registered_change(json_payload)
        else:
            await self._process_unregistered_change(json_payload)

    async def _check_registration_need(self, json_payload: str):
        if json_payload["actionType"] in ["ADD", "REMOVE", "UPDATE", "MERGE"]:
            if json_payload["targetType"] == "DOCUMENT":
                return True
        else:
            return False

    async def _process_registered_change(self, json_payload: str):
        try:
            change = Change.model_validate(json_payload)
        except ValidationError as e:
            # no valid Change can be built: the failure event is the only record
            await change_failed.send_async(
                self, fields=self._invalid_change_fields(json_payload, e))
            raise ValueError(f"Failed to build Change object: {e}") from e
        # exceptions are handled in the base class
        await self.change_service.create_and_apply_change(change)

    @staticmethod
    def _invalid_change_fields(json_payload: dict, error: ValidationError) -> dict:
        """
        Build change-failed event fields from a raw payload that failed validation,
        so the originating application can still correlate the failure.
        """
        application = json_payload.get("application")
        raw_id = json_payload.get("id")
        return {
            "uid": f"{application}:{raw_id}" if application and raw_id else None,
            "id": raw_id,
            "application": application,
            "person_uid": json_payload.get("personUid"),
            "target_type": json_payload.get("targetType"),
            "target_uid": json_payload.get("targetUid"),
            "path": json_payload.get("path"),
            "action_type": json_payload.get("actionType"),
            "status": ChangeStatus.FAILED.value,
            "error_message": f"invalid message: {error}",
            "warnings": [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def _process_unregistered_change(self, json_payload: str):
        """
        Method handling different cases of unregistered changes
        """
        if json_payload["actionType"] == "FETCH":
            if json_payload["targetType"] != "HARVESTING":
                raise ValueError("Target type must be 'HARVESTING' for FETCH action type.")
            if not json_payload["targetUid"] or not isinstance(json_payload["targetUid"], str):
                raise ValueError("Target UID is required for "
                                 "FETCH action type and should be a string.")
            harvesters = json_payload.get("parameters", {}).get("platforms")
            if not isinstance(harvesters, list) or not harvesters:
                logger.error(
                    f"Invalid or empty harvesters in parameters: {json_payload.get('parameters')}")
                harvesters = None
            service = PeopleService()
            await service.signal_publications_to_be_updated(json_payload["targetUid"],
                                                            harvesters=harvesters,
                                                            mode=MessageMode.INTERACTIVE)
            logger.debug(f"Publications fetched for person {json_payload['targetUid']}.")
            return

        if json_payload["actionType"] in ["ADD", "UPDATE", "REMOVE"]:
            await self._process_identifier_action(json_payload)
            return

    async def _process_identifier_action(self, json_payload: dict):
        """
        Handle a person-identifier user action: ADD (re-uses a canceled relationship,
        overrides a non authenticated identifier), UPDATE (confirm existing, value unchanged)
        or REMOVE (cancels the identifier and triggers harvested-data cleanup).
        """
        action_type = json_payload["actionType"]
        if json_payload["targetType"] != "PERSON":
            raise ValueError(f"Target type must be 'PERSON' for unregistered "
                             f"{action_type} action type.")
        target_uid = json_payload.get("targetUid", None)
        if not target_uid or not isinstance(target_uid, str):
            raise ValueError(f"Target UID is required for person-related "
                             f"{action_type} action type and should be a string.")

        parameters = json_payload.get("parameters", {}) or {}
        if action_type == "REMOVE":
            # REMOVE carries the identifier fields directly in parameters
            identifier_fields = parameters
        else:
            identifier_fields = parameters.get("identifier") or {}
        identifier_type = (identifier_fields.get("type") or '').lower()
        identifier_value = identifier_fields.get("value", None)
        authenticated = bool(identifier_fields.get("authenticated", False))

        allowed_id_types = [PersonIdentifierType.ORCID.value,
                            PersonIdentifierType.IDHALS.value,
                            PersonIdentifierType.IDHALI.value,
                            PersonIdentifierType.IDREF.value]
        if not identifier_value or identifier_type not in allowed_id_types:
            raise ValueError(
                f"No identifier or identifier type given by message "
                f"for person {target_uid}. No identifier {action_type} possible."
            )

        service = PeopleService()
        if action_type == "ADD":
            await service.add_identifier(target_uid, identifier_type,
                                         identifier_value, authenticated,
                                         json_payload["timestamp"],
                                         force_recompute=True)
        elif action_type == "UPDATE":
            await service.confirm_identifier(target_uid, identifier_type,
                                             identifier_value, authenticated,
                                             json_payload["timestamp"])
        else:
            await service.remove_identifier(target_uid, identifier_type,
                                            identifier_value)
