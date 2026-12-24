"""
Tests of the AuthorityOrganizationDAO methods used to repair the authority organization state
shared by organisations without identifiers.
"""
import pytest

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.authority_organization_dao import AuthorityOrganizationDAO
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.models.authority_organization_state import AuthorityOrganizationState
from app.models.literal import Literal

SHARED_UID = "shared-state-test"

_SHARED_STATE_GRAPH = """
CREATE (o:AuthorityOrganization:AuthorityOrganizationState {
  uid: $uid, identifier_signature: $signature, normalized_name: 'laboratoirealpha',
  display_names: ['Laboratoire Alpha'], type: 'organization', type_origin: 'harvest',
  source_organization_uids: [], excluded_identifiers: []})
CREATE (o)-[:HAS_NAME]->(:Literal {value: 'Laboratoire Alpha', language: 'und',
  type: 'authority_organization_state_name'})
WITH o
UNWIND ['doc-1', 'doc-2'] AS doc_uid
CREATE (d:Document {uid: doc_uid})
CREATE (d)-[:HAS_CONTRIBUTION]->(c:Contribution)
CREATE (c)-[:HAS_AFFILIATION_STATEMENT]->(o)
"""


def _get_authority_org_dao() -> AuthorityOrganizationDAO:
    factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
    return factory.get_dao(AuthorityOrganizationState)


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return await result.data()


async def _create_shared_state() -> None:
    await _run(_SHARED_STATE_GRAPH, uid=SHARED_UID,
               signature=AuthorityOrganizationDAO.compute_identifier_signature([]))


@pytest.mark.asyncio
async def test_find_shared_state_and_its_documents():
    """
    GIVEN a state keyed by the signature of an empty identifier set, affiliated to
          contributions of 2 documents
    WHEN the shared states, their documents and their other relations are read
    THEN the state is found, not set aside, with 2 contributions on 2 documents
    """
    dao = _get_authority_org_dao()
    await _create_shared_state()

    states = await dao.find_shared_authority_organization_states()
    assert [(s["uid"], s["set_aside"]) for s in states] == [(SHARED_UID, False)]

    contribution_count, document_uids = \
        await dao.get_documents_affiliated_to_authority_organization(SHARED_UID)
    assert contribution_count == 2
    assert sorted(document_uids) == ["doc-1", "doc-2"]

    assert await dao.count_authority_organization_foreign_relations(SHARED_UID) == {
        "HAS_AFFILIATION_STATEMENT": 2}


@pytest.mark.asyncio
async def test_find_shared_state_returns_nothing_on_a_sound_graph():
    """
    GIVEN a graph with a name-keyed state without identifiers only
    WHEN the shared states are read
    THEN none is found
    """
    dao = _get_authority_org_dao()
    state = AuthorityOrganizationState()
    state.set_names([Literal(value="Laboratoire Alpha")])
    await dao.create_authority_organization_state(state)

    assert await dao.find_shared_authority_organization_states() == []


@pytest.mark.asyncio
async def test_set_aside_state_cannot_be_matched_and_is_still_found():
    """
    GIVEN a shared state named 'Laboratoire Alpha'
    WHEN it is set aside
    THEN looking up its former normalized name returns nothing, creating a state with that name
         gives a new node, and the set-aside state is still found as shared
    """
    dao = _get_authority_org_dao()
    await _create_shared_state()

    await dao.set_authority_organization_state_aside(SHARED_UID)

    assert await dao.get_states_by_normalized_name("laboratoirealpha") == []
    state = AuthorityOrganizationState()
    state.set_names([Literal(value="Laboratoire Alpha")])
    created = await dao.create_authority_organization_state(state)
    assert created.uid != SHARED_UID

    states = await dao.find_shared_authority_organization_states()
    assert [(s["uid"], s["set_aside"]) for s in states] == [(SHARED_UID, True)]


@pytest.mark.asyncio
async def test_unlink_then_delete_shared_state():
    """
    GIVEN a shared state pointed to by affiliation statements only
    WHEN its affiliation statements are deleted, then the state is deleted if unreferenced
    THEN 2 statements are deleted, the state is deleted, and its name literal remains
    """
    dao = _get_authority_org_dao()
    await _create_shared_state()

    assert not await dao.delete_unreferenced_authority_organization_state(SHARED_UID)
    assert await dao.delete_authority_organization_affiliation_statements(SHARED_UID) == 2
    assert await dao.count_authority_organization_foreign_relations(SHARED_UID) == {}
    assert await dao.delete_unreferenced_authority_organization_state(SHARED_UID)

    assert await dao.find_shared_authority_organization_states() == []
    literals = await _run("MATCH (l:Literal {value: 'Laboratoire Alpha'}) RETURN count(l) AS n")
    assert literals[0]["n"] == 1


@pytest.mark.asyncio
async def test_shared_state_providing_a_funding_is_not_deleted():
    """
    GIVEN a shared state that also provides a funding (an outgoing project relation)
    WHEN its affiliation statements are deleted, then the state is deleted if unreferenced
    THEN the state and its PROVIDES relation are kept, and PROVIDES is reported
    """
    dao = _get_authority_org_dao()
    await _create_shared_state()
    await _run("MATCH (o:AuthorityOrganizationState {uid: $uid}) "
               "CREATE (o)-[:PROVIDES {position: 'main'}]->(:Funding {uid: 'funding-1'})",
               uid=SHARED_UID)

    await dao.delete_authority_organization_affiliation_statements(SHARED_UID)
    assert await dao.count_authority_organization_foreign_relations(SHARED_UID) == {
        "PROVIDES": 1}
    assert not await dao.delete_unreferenced_authority_organization_state(SHARED_UID)
    provides = await _run("MATCH (:AuthorityOrganizationState {uid: $uid})-[r:PROVIDES]->() "
                          "RETURN count(r) AS n", uid=SHARED_UID)
    assert provides[0]["n"] == 1
