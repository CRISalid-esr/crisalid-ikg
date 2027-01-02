"""
Positions a responsibility may refer to.

Not to be confused with `app.models.positions.Position`, the statutory corps of employments.
"""
from enum import Enum
from typing import Annotated, NamedTuple, Optional

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.models.literal import Literal
from app.models.organization_types import GenericOrganizationType

POSITION_CODE_SEPARATOR = "/"


class PositionCategory(str, Enum):
    """What a position is for"""
    ORGANIZATIONAL = "organizational"
    ACCESS_CONTROL = "access_control"


class GenericPositionCode(str, Enum):
    """
    Closed list of generic codes: subset of the BCN / SupAnn nomenclature, completed by
    two access-control codes specific to CRISalid (TECH_ADMIN, FUNC_ADMIN)
    """
    P00 = "P00"  # Président/Présidente / President
    P10 = "P10"  # Vice-président/Vice-présidente / Vice-President
    P50 = "P50"  # Secrétaire général/Secrétaire générale / Secretary General
    # Secrétaire général adjoint/Secrétaire générale adjointe / Deputy Secretary General
    P51 = "P51"
    P70 = "P70"  # Administrateur/Administratrice / Administrator
    P71 = "P71"  # Administrateur/Administratrice provisoire / Interim Administrator
    D30 = "D30"  # Directeur/Directrice / Director
    D35 = "D35"  # Doyen/Doyenne / Dean
    J60 = "J60"  # Directeur adjoint/Directrice adjointe / Deputy Director
    F10 = "F10"  # Chef/Cheffe de service / Head of Service
    J61 = "J61"  # Chef de service adjoint/Cheffe de service adjointe / Deputy Head of Service
    R00 = "R00"  # Responsable / Head
    R40 = "R40"  # Responsable administratif/Responsable administrative / Administrative Manager
    H40 = "H40"  # Chargé/Chargée de mission / Mission Officer
    TECH_ADMIN = "TECH_ADMIN"  # Administrateur/Administratrice technique / Technical Administrator
    # Administrateur fonctionnel/Administratrice fonctionnelle / Functional Administrator
    FUNC_ADMIN = "FUNC_ADMIN"


class GenericPosition(NamedTuple):
    """Rules attached to a generic code, inherited by its local positions"""
    category: PositionCategory
    organization_types: frozenset[GenericOrganizationType]


def _organizational(*organization_types: GenericOrganizationType) -> GenericPosition:
    return GenericPosition(PositionCategory.ORGANIZATIONAL, frozenset(organization_types))


_INSTITUTION = GenericOrganizationType.INSTITUTION
_SUBDIVISION = GenericOrganizationType.INSTITUTION_SUBDIVISION
_DOCTORAL_SCHOOL = GenericOrganizationType.DOCTORAL_SCHOOL
_UNIT = GenericOrganizationType.UNIT
_UNIT_SUBDIVISION = GenericOrganizationType.UNIT_SUBDIVISION
_TEAM = GenericOrganizationType.TEAM

GENERIC_POSITIONS: dict[GenericPositionCode, GenericPosition] = {
    GenericPositionCode.P00: _organizational(_INSTITUTION),
    GenericPositionCode.P10: _organizational(_INSTITUTION),
    GenericPositionCode.P50: _organizational(_INSTITUTION),
    GenericPositionCode.P51: _organizational(_INSTITUTION),
    GenericPositionCode.P70: _organizational(_INSTITUTION),
    GenericPositionCode.P71: _organizational(_INSTITUTION),
    GenericPositionCode.D30: _organizational(
        _UNIT, _SUBDIVISION, _DOCTORAL_SCHOOL, _INSTITUTION),
    GenericPositionCode.D35: _organizational(_SUBDIVISION),
    GenericPositionCode.J60: _organizational(
        _UNIT, _SUBDIVISION, _DOCTORAL_SCHOOL, _INSTITUTION),
    GenericPositionCode.F10: _organizational(_UNIT),
    GenericPositionCode.J61: _organizational(_UNIT),
    GenericPositionCode.R00: _organizational(_TEAM, _UNIT, _UNIT_SUBDIVISION),
    GenericPositionCode.R40: _organizational(_UNIT, _SUBDIVISION, _DOCTORAL_SCHOOL),
    GenericPositionCode.H40: _organizational(*GenericOrganizationType),
    GenericPositionCode.TECH_ADMIN: GenericPosition(
        PositionCategory.ACCESS_CONTROL, frozenset(GenericOrganizationType)),
    GenericPositionCode.FUNC_ADMIN: GenericPosition(
        PositionCategory.ACCESS_CONTROL, frozenset(GenericOrganizationType)),
}


def _without_separator(local_code: str) -> str:
    if POSITION_CODE_SEPARATOR in local_code:
        raise ValueError(f"a local code cannot contain {POSITION_CODE_SEPARATOR!r}")
    return local_code


LocalPositionCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
    AfterValidator(_without_separator),
]


class ResponsibilityPosition(BaseModel):
    """
    A generic position, or a local position refining a generic one
    """
    generic_code: GenericPositionCode
    local_code: Optional[LocalPositionCode] = None
    labels: list[Literal] = Field(default_factory=list)

    @property
    def code(self) -> str:
        """Unique key: the generic code, followed by the local code if there is one"""
        if self.local_code is None:
            return self.generic_code.value
        return f"{self.generic_code.value}{POSITION_CODE_SEPARATOR}{self.local_code}"

    @property
    def category(self) -> PositionCategory:
        """Category inherited from the generic code"""
        return GENERIC_POSITIONS[self.generic_code].category

    def applies_to(self, organization_type: GenericOrganizationType) -> bool:
        """
        :param organization_type: kind of organisation unit
        :return: True if the position may be held in this kind of organisation unit
        """
        return organization_type in GENERIC_POSITIONS[self.generic_code].organization_types
