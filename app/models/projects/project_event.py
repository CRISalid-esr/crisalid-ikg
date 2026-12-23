"""
Pydantic models of the `projects_event` message contract (format version 0.1.0),
kept in step with `contracts/projects_event/schema.json` of the CRISalid directory bridge.

These are message models only: embedded agents are converted to source models
when they need to be written to the graph.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from enum import Enum
from typing import Annotated, ClassVar, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProjectEventType(str, Enum):
    """Event types of a projects_event message"""
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    DELETED = "deleted"


class ProjectKind(str, Enum):
    """Kinds of project nodes"""
    PROJECT = "project"
    WORK_PACKAGE = "work_package"
    TASK = "task"


class ProjectStatus(str, Enum):
    """Statuses of a project node"""
    IN_PREPARATION = "in_preparation"
    AWAITING_START = "awaiting_start"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    ABORTED = "aborted"


class SubjectScheme(str, Enum):
    """Schemes of project subjects"""
    ERC = "erc"
    LOCAL = "local"
    KEYWORD = "keyword"


class ProjectContributionRole(str, Enum):
    """Roles of a project contribution"""
    PRINCIPAL_INVESTIGATOR = "principal_investigator"
    PROJECT_MEMBER = "project_member"
    PROJECT_MANAGER = "project_manager"
    HOST_STRUCTURE = "host_structure"
    MANAGING_STRUCTURE = "managing_structure"
    COORDINATOR = "coordinator"
    BENEFICIARY = "beneficiary"
    ASSOCIATED_PARTNER = "associated_partner"
    AFFILIATED_ENTITY = "affiliated_entity"
    SUBCONTRACTOR = "subcontractor"


class FunderPosition(str, Enum):
    """Positions of a funding provider or application addressee"""
    FUNDER = "funder"
    CO_FUNDER = "co_funder"


class RequesterPosition(str, Enum):
    """Positions of a funding application requester"""
    PRINCIPAL_INVESTIGATOR = "principal_investigator"
    COORDINATOR = "coordinator"
    BENEFICIARY = "beneficiary"
    ASSOCIATED_PARTNER = "associated_partner"
    AFFILIATED_ENTITY = "affiliated_entity"
    SUBCONTRACTOR = "subcontractor"


class FundingStatus(str, Enum):
    """Statuses of a funding"""
    PLANNED = "planned"
    REQUESTED = "requested"
    GRANTED = "granted"
    NOT_GRANTED = "not_granted"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    TERMINATED = "terminated"


class FundingApplicationStatus(str, Enum):
    """Statuses of a funding application"""
    IN_PREPARATION = "in_preparation"
    SUBMITTED = "submitted"
    REJECTED = "rejected"
    ACCEPTED = "accepted"


class _MessageModel(BaseModel):
    """Base of the message models: unknown fields are rejected, as in the contract"""
    model_config = ConfigDict(extra="forbid")


class MessageIdentifier(_MessageModel):
    """Typed identifier of an entity of the message"""
    type: str = Field(min_length=1)
    value: str = Field(min_length=1)


class MessageLiteral(_MessageModel):
    """Language-tagged string of the message"""
    value: str = Field(min_length=1)
    language: str = Field(min_length=2)


class MessageSubject(_MessageModel):
    """Subject of a project node (validated, not stored)"""
    scheme: SubjectScheme
    code: Optional[str] = None
    label: Optional[str] = None


class _OscarIdentified(_MessageModel):
    """
    An entity carrying an identifier list with exactly one identifier of type `oscar`
    """
    OSCAR_IDENTIFIER_TYPE: ClassVar[str] = "oscar"

    identifiers: List[MessageIdentifier]

    @model_validator(mode="after")
    def _check_single_oscar_identifier(self):
        count = sum(1 for i in self.identifiers if i.type == self.OSCAR_IDENTIFIER_TYPE)
        if count != 1:
            raise ValueError(
                f"{type(self).__name__} must carry exactly one identifier of type "
                f"'{self.OSCAR_IDENTIFIER_TYPE}', found {count}"
            )
        return self

    @property
    def oscar_key(self) -> str:
        """Value of the `oscar` identifier"""
        return self.identifier_value(self.OSCAR_IDENTIFIER_TYPE)

    def identifier_value(self, identifier_type: str) -> Optional[str]:
        """Value of the first identifier of the given type, if any"""
        return next(
            (i.value for i in self.identifiers if i.type == identifier_type), None
        )


class _OwnedEntity(_OscarIdentified):
    """An entity owned by a project, whose uid is its `oscar` identifier"""

    @property
    def uid(self) -> str:
        """Graph uid: the value of the `oscar` identifier, unchanged"""
        return self.oscar_key


class EmbeddedPerson(_OscarIdentified):
    """Person embedded in a message"""
    entity: Literal["person"]
    given_name: Optional[str] = None
    family_name: Optional[str] = None


class EmbeddedOrganisation(_OscarIdentified):
    """Organisation embedded in a message"""
    entity: Literal["organisation"]
    name: Optional[str] = None
    short_name: Optional[str] = None
    type_label: Optional[str] = None
    country_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$")
    city: Optional[str] = None
    url: Optional[str] = None


EmbeddedAgent = Annotated[
    Union[EmbeddedPerson, EmbeddedOrganisation], Field(discriminator="entity")
]


class ProjectContributionMessage(_OwnedEntity):
    """Contribution of an agent to a project node"""
    contributor: EmbeddedAgent
    role: ProjectContributionRole
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    funding: Optional[str] = None


class Funder(_MessageModel):
    """Provider of a funding, or addressee of an application"""
    organisation: EmbeddedOrganisation
    position: FunderPosition


class Requester(_MessageModel):
    """Requester of a funding application"""
    agent: EmbeddedAgent
    position: RequesterPosition


class FundingApplicationMessage(_OwnedEntity):
    """Application for a funding"""
    status: Optional[FundingApplicationStatus] = None
    addressees: List[Funder]
    requesters: List[Requester]


class MonetaryAmount(_MessageModel):
    """Monetary amount, as a decimal string and an ISO 4217 currency code"""
    value: str = Field(pattern=r"^-?[0-9]+\.[0-9]{2}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class FundingMessage(_OwnedEntity):
    """Funding of a project node"""
    name: Optional[str] = None
    status: Optional[FundingStatus] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    monetary_amount: Optional[MonetaryAmount] = None
    providers: List[Funder]
    application: FundingApplicationMessage


class ProjectNodeMessage(_OwnedEntity):
    """A project, work package or task, with its nested entities"""
    kind: ProjectKind
    code: Optional[str] = None
    names: List[MessageLiteral] = Field(min_length=1)
    acronym: Optional[str] = None
    status: Optional[ProjectStatus] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    subjects: List[MessageSubject]
    public_description: Optional[List[MessageLiteral]] = Field(default=None, min_length=1)
    internal_description: Optional[List[MessageLiteral]] = Field(default=None, min_length=1)
    generated_description: Optional[List[MessageLiteral]] = Field(default=None, min_length=1)
    parts: List[ProjectNodeMessage]
    contributions: List[ProjectContributionMessage]
    fundings: List[FundingMessage]

    @model_validator(mode="after")
    def _check_parts_kind(self):
        for part in self.parts:
            if part.kind == ProjectKind.PROJECT:
                raise ValueError(
                    f"Part {part.uid} of {self.uid} must be a work package or a task"
                )
        return self

    def iter_nodes(self):
        """Yield this node and all its parts, depth first"""
        yield self
        for part in self.parts:
            yield from part.iter_nodes()


class ProjectsEvent(_MessageModel):
    """Content of a projects_event message"""
    type: ProjectEventType
    data: ProjectNodeMessage

    @model_validator(mode="after")
    def _check_top_level_kind(self):
        if self.data.kind != ProjectKind.PROJECT:
            raise ValueError(
                f"Top-level node {self.data.uid} must be of kind 'project', "
                f"not '{self.data.kind.value}'"
            )
        return self

    def data_hash(self) -> str:
        """SHA-256 of the project data, serialised with sorted keys"""
        payload = json.dumps(
            self.data.model_dump(mode="json", exclude_none=True),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ProjectsEventMessage(_MessageModel):
    """A projects_event message, as published on the directory exchange"""
    projects_event: ProjectsEvent
