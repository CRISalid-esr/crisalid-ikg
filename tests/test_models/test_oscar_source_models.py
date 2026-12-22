from app.models.harvesting_sources import HarvestingSource
from app.models.identifier_types import PersonIdentifierType, OrganizationIdentifierType
from app.models.source_organizations import SourceOrganization
from app.models.source_people import SourcePerson


def test_oscar_identifier_types_from_str():
    """
    Given the identifier types introduced for Oscar
    When they are read from their string value
    Then the enum members are returned
    """
    assert PersonIdentifierType.from_str("oscar") == PersonIdentifierType.OSCAR
    assert OrganizationIdentifierType.from_str("oscar") == OrganizationIdentifierType.OSCAR
    assert OrganizationIdentifierType.from_str("vat") == OrganizationIdentifierType.VAT
    assert OrganizationIdentifierType.from_str("duns") == OrganizationIdentifierType.DUNS


def test_oscar_source_organization_uid():
    """
    Given a source organization of source oscar
    When it is built
    Then its uid is <source>-<source_identifier>
    """
    organization = SourceOrganization(
        source="oscar",
        source_identifier="oscar:organization:6415",
        name="Fondation Exemple",
        identifiers=[{"type": "vat", "value": "FR00123456789"}],
    )
    assert organization.source == HarvestingSource.OSCAR
    assert organization.uid == "oscar-oscar:organization:6415"


def test_oscar_source_person_uid():
    """
    Given a source person of source oscar
    When it is built
    Then its uid is <source>-<source_identifier>
    """
    person = SourcePerson(
        source="oscar",
        source_identifier="oscar:person:9412",
        name="Luca Ferrandi",
        first_name="Luca",
        last_name="Ferrandi",
    )
    assert person.source == HarvestingSource.OSCAR
    assert person.uid == "oscar-oscar:person:9412"
