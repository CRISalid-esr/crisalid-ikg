"""
Public identifiers of the institution's own persons and organisation units
"""
from enum import Enum

from pydantic import BaseModel, Field


class PublicIdentifierLabel(str, Enum):
    """Neo4j labels of the nodes that have a public identifier"""
    PERSON = "Person"
    ORGANIZATION_UNIT = "OrganizationUnit"


class PublicIdentifier(BaseModel):
    """The public identifier of a node, designated by its label and uid"""
    label: PublicIdentifierLabel
    uid: str
    public_id: str


class PublicIdentifierImport(BaseModel):
    """What an import does, or would do, with each public identifier it is given"""
    written: list[PublicIdentifier] = Field(default_factory=list)
    unchanged: list[PublicIdentifier] = Field(default_factory=list)
    not_found: list[PublicIdentifier] = Field(default_factory=list)
    external: list[PublicIdentifier] = Field(default_factory=list)
    conflicts: list[PublicIdentifier] = Field(default_factory=list)

    @property
    def has_refusals(self) -> bool:
        """Whether nodes of the graph were left unchanged against the file"""
        return bool(self.external or self.conflicts)
