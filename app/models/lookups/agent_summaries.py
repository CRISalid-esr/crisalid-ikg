"""
Short descriptions of persons and organisation units, as found by lookups
"""
from typing import Optional

from pydantic import BaseModel, Field

from app.models.literal import Literal
from app.models.organization_types import GenericOrganizationType


class IdentifierSummary(BaseModel):
    """Identifier as stored in the graph"""
    type: str
    value: str


class PersonSummary(BaseModel):
    """What is needed to recognise a person"""
    uid: str
    display_name: Optional[str] = None
    external: bool = False
    identifiers: list[IdentifierSummary] = Field(default_factory=list)


class OrganizationUnitSummary(BaseModel):
    """What is needed to recognise an organisation unit"""
    uid: str
    # most specific Neo4j label, e.g. ResearchUnit
    type: str
    generic_type: Optional[GenericOrganizationType] = None
    external: bool = False
    long_labels: list[Literal] = Field(default_factory=list)
    short_labels: list[Literal] = Field(default_factory=list)
    identifiers: list[IdentifierSummary] = Field(default_factory=list)
