"""
Outcome of the resolution of an agent embedded in a project message.
"""
from enum import Enum

from pydantic import BaseModel, ConfigDict


class ProjectAgentLabel(str, Enum):
    """Graph label under which a resolved agent is found by uid"""
    PERSON = "Person"
    ORGANIZATION_UNIT = "OrganizationUnit"
    AUTHORITY_ORGANIZATION = "AuthorityOrganization"


class ResolvedAgent(BaseModel):
    """A graph agent that an embedded person or organisation resolved to"""
    model_config = ConfigDict(frozen=True)

    uid: str
    label: ProjectAgentLabel


class SkippedAgent:  # pylint: disable=too-few-public-methods
    """
    Marker of an embedded agent that could not be resolved (directory key unknown
    to the graph). Distinct from any ResolvedAgent.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "SKIPPED_AGENT"

    def __bool__(self) -> bool:
        return False


SKIPPED_AGENT = SkippedAgent()

AgentResolution = ResolvedAgent | SkippedAgent
