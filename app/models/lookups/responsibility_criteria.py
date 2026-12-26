"""
Search criteria of responsibilities
"""
from datetime import date
from typing import Optional

from pydantic import BaseModel

from app.models.organization_types import OrganizationUnitLabel
from app.models.responsibility_positions import GenericPositionCode, PositionCategory


class ResponsibilityCriteria(BaseModel):
    """
    Search criteria, all optional and combined with AND
    """
    uid: Optional[str] = None
    person_uid: Optional[str] = None
    organization_uid: Optional[str] = None
    organization_label: Optional[OrganizationUnitLabel] = None
    position_code: Optional[str] = None
    # includes the local positions of the generic code
    generic_code: Optional[GenericPositionCode] = None
    category: Optional[PositionCategory] = None
    # only responsibilities current at this date
    at: Optional[date] = None
