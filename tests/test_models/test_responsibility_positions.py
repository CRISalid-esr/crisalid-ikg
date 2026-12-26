import pytest
from pydantic import ValidationError

from app.models.organization_types import GenericOrganizationType as Kind
from app.models.responsibility_positions import GENERIC_POSITIONS, GenericPositionCode, \
    PositionCategory, ResponsibilityPosition

INSTITUTION_ONLY = {Kind.INSTITUTION}
DIRECTION = {
    Kind.UNIT, Kind.INSTITUTION_SUBDIVISION, Kind.DOCTORAL_SCHOOL, Kind.INSTITUTION}
ANY = set(Kind)

# The table of docs/intents/responsibilities.md
EXPECTED = {
    "P00": (INSTITUTION_ONLY, "organizational"),
    "P10": (INSTITUTION_ONLY, "organizational"),
    "P50": (INSTITUTION_ONLY, "organizational"),
    "P51": (INSTITUTION_ONLY, "organizational"),
    "P70": (INSTITUTION_ONLY, "organizational"),
    "P71": (INSTITUTION_ONLY, "organizational"),
    "D30": (DIRECTION, "organizational"),
    "D35": ({Kind.INSTITUTION_SUBDIVISION}, "organizational"),
    "J60": (DIRECTION, "organizational"),
    "F10": ({Kind.UNIT}, "organizational"),
    "J61": ({Kind.UNIT}, "organizational"),
    "R00": ({Kind.TEAM, Kind.UNIT, Kind.UNIT_SUBDIVISION}, "organizational"),
    "R40": ({Kind.UNIT, Kind.INSTITUTION_SUBDIVISION, Kind.DOCTORAL_SCHOOL},
            "organizational"),
    "H40": (ANY, "organizational"),
    "TECH_ADMIN": (ANY, "access_control"),
    "FUNC_ADMIN": (ANY, "access_control"),
}


def test_registry_is_the_closed_list():
    """The registry has the expected generic codes, and no other"""
    assert {code.value for code in GENERIC_POSITIONS} == set(EXPECTED)
    assert set(GENERIC_POSITIONS) == set(GenericPositionCode)


@pytest.mark.parametrize("code", EXPECTED)
def test_generic_position_rules(code):
    """Each generic code has the expected category and applies to the expected kinds only"""
    kinds, category = EXPECTED[code]
    position = ResponsibilityPosition(generic_code=code)
    assert position.code == code
    assert position.category is PositionCategory(category)
    assert {kind for kind in Kind if position.applies_to(kind)} == kinds


def test_local_position_inherits_from_its_generic_code():
    """
    Given a local position under P10
    Then its code is made of both codes, and its rules are those of P10
    """
    position = ResponsibilityPosition(generic_code="P10", local_code="VP_RECHERCHE")
    assert position.code == "P10/VP_RECHERCHE"
    assert position.category is PositionCategory.ORGANIZATIONAL
    assert {kind for kind in Kind if position.applies_to(kind)} == INSTITUTION_ONLY


@pytest.mark.parametrize("values", [
    {"generic_code": "Z99"},
    {"generic_code": "P10", "local_code": "VP/RECHERCHE"},
    {"generic_code": "P10", "local_code": " "},
])
def test_invalid_codes_are_rejected(values):
    """Unknown generic codes, and local codes empty or with a separator, are rejected"""
    with pytest.raises(ValidationError):
        ResponsibilityPosition(**values)
