"""
Organization unit model hierarchy for research structures.
"""
import re
from datetime import date
from typing import Optional, Union, Annotated
from typing import Literal as TypingLiteral

from pydantic import BaseModel, Field, model_validator, field_validator, TypeAdapter

from app.models.agent_identifiers import OrganizationIdentifier
from app.models.agents import Agent
from app.models.identifier_types import OrganizationIdentifierType
from app.models.literal import Literal
from app.models.organization_types import (
    GenericOrganizationType,
    MissionType,
    NationalOrganizationType,
    OrgMembershipPosition,
    ALLOWED_NATIONAL_TYPES_BY_GENERIC_TYPE,
)
from app.models.structured_physical_address import StructuredPhysicalAddress
from app.models.text_literal import TextLiteral


class ElectronicalAddress(BaseModel):
    """A web or electronic address."""
    uri: str


def _normalize_yyyymmdd(v):
    """Convert compact YYYYMMDD strings to ISO YYYY-MM-DD before date parsing."""
    if isinstance(v, str) and re.fullmatch(r'\d{8}', v):
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    return v


class OrgInclusion(BaseModel):
    """Reified PART_OF relationship (strong inclusion)."""
    target: str
    start_date: Optional[date] = None
    end_date: Optional[date] = None

    @field_validator('start_date', 'end_date', mode='before')
    @classmethod
    def _normalize_date(cls, v):
        return _normalize_yyyymmdd(v)


class OrgMembership(BaseModel):
    """Reified MEMBER_OF relationship (weak membership/supervision)."""
    target: str
    position: Optional[OrgMembershipPosition] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None

    @field_validator('start_date', 'end_date', mode='before')
    @classmethod
    def _normalize_date(cls, v):
        return _normalize_yyyymmdd(v)


class OrganizationBase(Agent[OrganizationIdentifierType]):
    """
    Base class for all research organization structures.
    All concrete subtypes share the OrganizationUnit label in Neo4j.
    """
    uid: Optional[str] = None
    # Assigned by the graph: DAOs overwrite any received value
    public_id: Optional[str] = None
    external: bool = False
    generic_type: GenericOrganizationType
    national_type: Optional[NationalOrganizationType] = None
    local_types: list[Literal] = Field(default_factory=list)
    short_labels: list[Literal] = Field(default_factory=list)
    long_labels: list[Literal] = Field(default_factory=list)
    descriptions: list[TextLiteral] = Field(default_factory=list)
    identifiers: list[OrganizationIdentifier] = Field(default_factory=list)
    addresses: list[StructuredPhysicalAddress] = Field(default_factory=list)
    electronical_addresses: list[ElectronicalAddress] = Field(default_factory=list)
    hal_collection: Optional[str] = None
    memberships: list[OrgMembership] = Field(default_factory=list)
    parents: list[OrgInclusion] = Field(default_factory=list)

    @field_validator('hal_collection', mode='before')
    @classmethod
    def _normalize_hal_collection(cls, v):
        """Strip the HAL collection URL; blank values become None."""
        if isinstance(v, str):
            v = v.strip()
        return v or None

    @staticmethod
    def _parse_local_type(lt):
        """Accept a Literal dict or a 'value[lang]' / 'value' string."""
        if not isinstance(lt, str):
            return lt
        m = re.match(r'^(.*)\[([a-z]{2,3})\]\s*$', lt.strip())
        if m:
            return {'value': m.group(1).strip(), 'language': m.group(2)}
        return {'value': lt.strip()}

    @classmethod
    def _parse_contacts(cls, contacts: list, addresses: list, electronical_addresses: list):
        for contact in contacts:
            fmt = contact.get('format')
            value = contact.get('value') or {}
            if fmt == 'structured_physical_address':
                addr: dict = {}
                for field_name in ('street', 'city', 'zip_code', 'country', 'state_or_province'):
                    raw = value.get(field_name)
                    if raw:
                        addr[field_name] = [{'value': raw, 'language': 'und'}]
                if addr:
                    addresses.append(addr)
            elif fmt == 'website_address':
                cls._add_website_address(value.get('uri'), electronical_addresses)

    @staticmethod
    def _add_website_address(uri, electronical_addresses: list):
        """Append a stripped, non-blank uri unless it is already present."""
        if not isinstance(uri, str):
            return
        uri = uri.strip()
        if not uri:
            return
        known = {
            ea.get('uri') if isinstance(ea, dict) else getattr(ea, 'uri', None)
            for ea in electronical_addresses
        }
        if uri not in known:
            electronical_addresses.append({'uri': uri})

    @classmethod
    def _parse_relationships(cls, relationships: list, memberships: list, parents: list):
        for rel in relationships:
            rel_type = rel.get('type')
            target = rel.get('target')
            if not target:
                continue
            start_date = rel.get('start_date')
            end_date = rel.get('end_date')
            subtype = rel.get('subtype')
            if rel_type == 'member_of':
                membership: dict = {'target': target, 'start_date': start_date,
                                    'end_date': end_date}
                if subtype:
                    membership['position'] = subtype
                memberships.append(membership)
            elif rel_type == 'part_of':
                parents.append({'target': target, 'start_date': start_date, 'end_date': end_date})

    @model_validator(mode='before')
    @classmethod
    def _normalize_input(cls, data):
        """Rename legacy fields and parse contacts/relationships into typed lists."""
        if not isinstance(data, dict):
            return data

        if 'type' in data and 'national_type' not in data:
            data['national_type'] = data.pop('type')

        raw_local_types = data.get('local_types')
        if raw_local_types:
            data['local_types'] = [cls._parse_local_type(lt) for lt in raw_local_types]

        contacts = data.pop('contacts', None) or []
        addresses = list(data.get('addresses') or [])
        electronical_addresses = list(data.get('electronical_addresses') or [])
        cls._parse_contacts(contacts, addresses, electronical_addresses)
        data['addresses'] = addresses
        data['electronical_addresses'] = electronical_addresses

        relationships = data.pop('relationships', None) or []
        memberships = list(data.get('memberships') or [])
        parents = list(data.get('parents') or [])
        cls._parse_relationships(relationships, memberships, parents)
        data['memberships'] = memberships
        data['parents'] = parents
        return data

    @model_validator(mode='after')
    def _validate_type_constraints(self):
        """Ensure a national type, local type, or label is present; validate allowed types."""
        if not self.national_type and not self.local_types and not self.long_labels:
            raise ValueError(
                "Either national_type, at least one local_type, "
                "or at least one long_label is required"
            )
        if self.national_type is not None:
            allowed = ALLOWED_NATIONAL_TYPES_BY_GENERIC_TYPE.get(self.generic_type, set())
            if self.national_type not in allowed:
                raise ValueError(
                    f"national_type {self.national_type!r} is not allowed "
                    f"for generic_type {self.generic_type!r}"
                )
        return self

    @field_validator('identifiers', mode='after')
    @classmethod
    def _validate_identifiers(cls, identifiers):
        return cls._deduplicate_identifiers(identifiers)


# ── Non-unit concrete classes ──────────────────────────────────────────────────

class Institution(OrganizationBase):
    """A higher-education or research institution (UNIV, EPE, COMUE…)."""
    generic_type: TypingLiteral[GenericOrganizationType.INSTITUTION] = (
        GenericOrganizationType.INSTITUTION
    )


class InstitutionSubdivision(OrganizationBase):
    """A faculty, school, or other subdivision of an institution (UFR, FAC…)."""
    generic_type: TypingLiteral[GenericOrganizationType.INSTITUTION_SUBDIVISION] = (
        GenericOrganizationType.INSTITUTION_SUBDIVISION
    )


class DoctoralSchool(OrganizationBase):
    """A doctoral school attached to one or several institutions (ED…)."""
    generic_type: TypingLiteral[GenericOrganizationType.DOCTORAL_SCHOOL] = (
        GenericOrganizationType.DOCTORAL_SCHOOL
    )


class UnitSubdivision(OrganizationBase):
    """A subdivision of a research unit."""
    generic_type: TypingLiteral[GenericOrganizationType.UNIT_SUBDIVISION] = (
        GenericOrganizationType.UNIT_SUBDIVISION
    )


class Team(OrganizationBase):
    """A research team within a unit."""
    generic_type: TypingLiteral[GenericOrganizationType.TEAM] = (
        GenericOrganizationType.TEAM
    )


# ── Unit classes (discriminated by main_mission) ───────────────────────────────

class UnitBase(OrganizationBase):
    """Abstract base for unit types; discriminated by main_mission."""
    generic_type: TypingLiteral[GenericOrganizationType.UNIT] = (
        GenericOrganizationType.UNIT
    )
    main_mission: MissionType
    secondary_missions: list[MissionType] = Field(default_factory=list)


class ResearchUnit(UnitBase):
    """A research unit (UMR, UAR, UR, IRL…)."""
    main_mission: TypingLiteral[MissionType.RESEARCH] = MissionType.RESEARCH


class SupportUnit(UnitBase):
    """A unit providing scientific services."""
    main_mission: TypingLiteral[MissionType.SCIENTIFIC_SERVICES] = (
        MissionType.SCIENTIFIC_SERVICES
    )


class AdministrativeUnit(UnitBase):
    """A unit providing administrative services."""
    main_mission: TypingLiteral[MissionType.ADMINISTRATIVE_SERVICES] = (
        MissionType.ADMINISTRATIVE_SERVICES
    )


class TeachingUnit(UnitBase):
    """A unit whose primary mission is teaching (pedagogy)."""
    main_mission: TypingLiteral[MissionType.TEACHING] = MissionType.TEACHING


# ── Type aliases and adapters ──────────────────────────────────────────────────

Unit = Annotated[
    Union[ResearchUnit, SupportUnit, AdministrativeUnit, TeachingUnit],
    Field(discriminator='main_mission'),
]

NonUnitOrganizationUnit = Annotated[
    Union[Institution, InstitutionSubdivision, DoctoralSchool, UnitSubdivision, Team],
    Field(discriminator='generic_type'),
]

OrganizationUnit = Union[NonUnitOrganizationUnit, Unit]

# Instantiate once to avoid repeated schema-building overhead
unitAdapter: TypeAdapter = TypeAdapter(Unit)
nonUnitAdapter: TypeAdapter = TypeAdapter(NonUnitOrganizationUnit)
