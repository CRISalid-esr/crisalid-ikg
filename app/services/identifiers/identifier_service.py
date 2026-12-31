from typing import List

from pydantic import BaseModel

from app.config import get_app_settings
from app.models.agent_identifiers import AgentIdentifier, PersonIdentifier, OrganizationIdentifier
from app.models.identifier_types import AgentIdentifierType, PersonIdentifierType, \
    OrganizationIdentifierType


class AgentIdentifierService:
    """
    Service to handle
    """
    IDENTIFIER_SEPARATOR = "-"

    @classmethod
    def compute_uid_for(cls, entity: BaseModel) -> str:
        """
        Compute an ID based on the first available identifier type in the given order.
        :param entity: The entity to compute the ID for.
        :return: The computed ID.
        :raises ValueError: If no identifier type from the order is found.
        """
        identifier_order = cls._get_identifier_order(entity.__class__)

        for identifier_type in identifier_order:
            selected_identifier = next(
                (identifier for identifier in entity.identifiers
                 if identifier.type == identifier_type), None)
            if selected_identifier is not None:
                return (f"{selected_identifier.type.value}"
                        f"{cls.IDENTIFIER_SEPARATOR}"
                        f"{selected_identifier.value}")

        present = [f"{identifier.type.value}={identifier.value}"
                   for identifier in entity.identifiers]
        raise ValueError(
            f"Cannot compute uid for {entity.__class__.__name__}: no identifier of type "
            f"{[identifier_type.value for identifier_type in identifier_order]} present "
            f"(identifiers: {present or 'none'}).")

    @classmethod
    def compute_possible_uids_for(cls, entity: BaseModel) -> List[str]:
        """
        Compute a list of possible UIDs for the given entity.
        Order is defined by the identifier order in the settings.
        :param entity:
        :return:
        """
        identifier_order = cls._get_identifier_order(entity.__class__)
        uids = []
        for identifier_type in identifier_order:
            selected_identifier = next(
                (identifier for identifier in entity.identifiers
                 if identifier.type == identifier_type), None)
            if selected_identifier is not None:
                uids.append(f"{selected_identifier.type.value}"
                            f"{cls.IDENTIFIER_SEPARATOR}"
                            f"{selected_identifier.value}")
        return uids

    @classmethod
    def compute_identifier_from_uid(cls, entity_cls, unique_id: str) -> AgentIdentifier:
        """
        Compute an identifier from a unique ID.
        :param unique_id: The unique ID.
        :return: The computed identifier.
        """
        if cls.IDENTIFIER_SEPARATOR not in unique_id:
            raise ValueError(f"Invalid unique ID format: {unique_id}")
        identifier_type, identifier_value = unique_id.split(cls.IDENTIFIER_SEPARATOR, 1)
        if entity_cls.__name__ == "Person":
            return PersonIdentifier(type=PersonIdentifierType(identifier_type),
                                    value=identifier_value)
        if entity_cls.__module__ == "app.models.organization_unit" or entity_cls.__name__ in (
            "ResearchUnit", "Institution"
        ):
            return OrganizationIdentifier(type=OrganizationIdentifierType(identifier_type),
                                          value=identifier_value)
        raise ValueError(f"No identifier type defined for {entity_cls.__name__}.")

    @staticmethod
    def identifier_values_differ(identifiers_1: list[AgentIdentifier],
                                 identifiers_2: list[AgentIdentifier]) -> bool:
        """
        Compare two lists of agent identifiers on their (type, value) pairs only
        (validation / authentication flags are ignored)
        :param identifiers_1:
        :param identifiers_2:
        :return: True if the two lists do not carry the same (type, value) pairs
        """
        return ({(str(identifier.type), identifier.value) for identifier in identifiers_1}
                != {(str(identifier.type), identifier.value) for identifier in identifiers_2})

    @classmethod
    def _get_identifier_order(cls, entity_cls) -> List[AgentIdentifierType]:
        """
        Get the order of identifier types to prioritize when computing an ID.
        :return: The list of identifier types.
        """
        settings = get_app_settings()
        # Check module path to avoid circular imports
        if entity_cls.__name__ == "Person":
            return settings.person_identifier_order
        if entity_cls.__module__ == "app.models.organization_unit":
            return settings.organization_identifier_order
        # Legacy DAOs
        if entity_cls.__name__ == "ResearchUnit":
            return settings.research_unit_identifier_order
        if entity_cls.__name__ == "Institution":
            return settings.institution_identifier_order
        raise ValueError(f"No identifier order defined for {entity_cls.__name__}.")
