import pytest

from app.models.agent_identifiers import PersonIdentifier
from app.services.identifiers.identifier_service import AgentIdentifierService

LOCAL = PersonIdentifier(type="local", value="jdoe")
ORCID = PersonIdentifier(type="orcid", value="0000-0001-2345-6789")
OTHER_ORCID = PersonIdentifier(type="orcid", value="0000-0002-1825-0097")
VALIDATED_ORCID = PersonIdentifier(type="orcid", value="0000-0001-2345-6789", validated=True)


@pytest.mark.parametrize("first, second, expected", [
    ([], [], True),
    ([LOCAL, ORCID], [LOCAL, ORCID], True),
    ([LOCAL, ORCID], [ORCID, LOCAL], True),
    ([ORCID, OTHER_ORCID], [OTHER_ORCID, ORCID], True),
    ([LOCAL, ORCID], [LOCAL], False),
    ([LOCAL, ORCID], [LOCAL, OTHER_ORCID], False),
    ([LOCAL, ORCID], [LOCAL, VALIDATED_ORCID], False),
])
def test_identifiers_are_identical(first, second, expected):
    """Identifiers are compared with their flags, whatever their order"""
    assert AgentIdentifierService.identifiers_are_identical(first, second) is expected
