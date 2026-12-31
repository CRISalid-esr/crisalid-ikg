from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.graph.neo4j.neo4j_setup import Neo4jSetup

ENTERPRISE_CONSTRAINTS = (
    "agent_identifier_type_not_null",
    "agent_identifier_value_not_null",
)


async def _constraint_queries(edition: str) -> str:
    tx = AsyncMock()
    with patch("app.graph.neo4j.neo4j_setup.get_app_settings",
               return_value=SimpleNamespace(neo4j_edition=edition)):
        await Neo4jSetup._create_constraints(tx)  # pylint: disable=protected-access
    return "\n".join(str(call) for call in tx.run.call_args_list)


@pytest.mark.parametrize("edition, expected", [("community", False), ("enterprise", True)])
async def test_not_null_constraints_depend_on_edition(edition: str, expected: bool):
    """
    Given a Neo4j edition in the settings
    When the constraints are created
    Then the NOT NULL constraints are requested on the Enterprise edition only
    """
    queries = await _constraint_queries(edition)
    assert "person_uid_unique" in queries
    assert "person_public_id_unique" in queries
    assert "organization_unit_public_id_unique" in queries
    for name in ENTERPRISE_CONSTRAINTS:
        assert (name in queries) is expected
