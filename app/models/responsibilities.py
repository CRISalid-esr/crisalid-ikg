"""
Responsibilities held by persons in organisation units
"""
import re
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.literal import Literal
from app.models.organization_types import GenericOrganizationType
from app.models.responsibility_positions import ResponsibilityPosition


class ResponsibilityPerson(BaseModel):
    """The person who holds a responsibility"""
    uid: str
    display_name: Optional[str] = None


class ResponsibilityOrganization(BaseModel):
    """The organisation unit a responsibility targets"""
    uid: str
    generic_type: Optional[GenericOrganizationType] = None
    long_labels: list[Literal] = Field(default_factory=list)
    short_labels: list[Literal] = Field(default_factory=list)


class Responsibility(BaseModel):
    """
    Involvement of a person in an organisation unit, with a position and a period.
    Both dates are optional and inclusive.
    """
    uid: str
    person: ResponsibilityPerson
    organization: ResponsibilityOrganization
    position: ResponsibilityPosition
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    source: str = Field(min_length=1)
    # one-off labels, which take precedence over those of the position
    labels: list[Literal] = Field(default_factory=list)
    # set by the graph
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @field_validator("labels", mode="after")
    @classmethod
    def _validate_labels(cls, labels: list[Literal]) -> list[Literal]:
        if any(not label.value.strip() for label in labels):
            raise ValueError("a label cannot be empty")
        languages = [label.language for label in labels]
        for language in languages:
            if not re.fullmatch(r"[a-z]{2,3}", language):
                raise ValueError(f"invalid label language {language!r}")
        if len(set(languages)) < len(languages):
            raise ValueError("a responsibility has at most one label per language")
        return labels

    @model_validator(mode="after")
    def _dates_in_order(self) -> "Responsibility":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError(
                f"the start date {self.start_date} is after the end date {self.end_date}")
        return self


class ResponsibilityUpdate(BaseModel):
    """
    Changes to a responsibility. Fields left unset are not modified; a date explicitly set
    to None is removed.
    """
    position_code: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    # each label replaces the one in the same language
    labels: list[Literal] = Field(default_factory=list)
    removed_label_languages: list[str] = Field(default_factory=list)
