"""
Designation of a person or organisation unit by uid or identifier
"""
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

_NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AgentReference(BaseModel):
    """
    Either a uid, or an identifier type and value
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    uid: Optional[_NonBlank] = None
    identifier_type: Optional[_NonBlank] = None
    identifier_value: Optional[_NonBlank] = None

    @model_validator(mode="after")
    def _uid_or_identifier(self) -> "AgentReference":
        if (self.identifier_type is None) != (self.identifier_value is None):
            raise ValueError("an identifier needs both a type and a value")
        if (self.uid is None) == (self.identifier_type is None):
            raise ValueError("a reference is either a uid or an identifier")
        return self

    @classmethod
    def from_identifier(cls, identifier: str) -> "AgentReference":
        """
        :param identifier: identifier written as `type:value`; the value may contain colons
        :return: the reference
        """
        identifier_type, separator, value = identifier.partition(":")
        if not (separator and identifier_type.strip() and value.strip()):
            raise ValueError(f"Invalid identifier {identifier!r}: expected TYPE:VALUE")
        return cls(identifier_type=identifier_type, identifier_value=value)

    def __str__(self) -> str:
        return self.uid or f"{self.identifier_type}:{self.identifier_value}"
