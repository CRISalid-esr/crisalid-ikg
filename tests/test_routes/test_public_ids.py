from starlette.testclient import TestClient

from tests.fixtures.public_identifier_fixtures import FORGED, is_uuid4, stored_public_id


async def test_forged_value_in_requests(
        test_client: TestClient, person_a_json_data, research_unit_center_json_data):
    """
    Given a request body with a public_id
    When an agent is created, then updated
    Then both responses have the public_id assigned by the graph
    """
    for path, key, data in (
            ("/api/v1/person", "person", person_a_json_data),
            ("/api/v1/organization/research-unit", "structure", research_unit_center_json_data)):
        body = data | {"public_id": FORGED}
        created = test_client.post(path, json=body).json()[key]
        updated = test_client.put(path, json=body).json()[key]
        assert is_uuid4(created["public_id"]) and created["public_id"] != FORGED
        assert created["public_id"] == updated["public_id"]
        assert created["public_id"] == await stored_public_id(created["uid"])
