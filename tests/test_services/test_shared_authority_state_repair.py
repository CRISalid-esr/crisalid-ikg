"""
Issue #437: repair of graphs where organisations without identifiers were merged into a single
authority organization state (see specs/authority-organization-repair).

The damaged graph is reproduced from a sound one: the affiliations to states without
identifiers are moved to one state keyed by the signature of an empty identifier set, named
after one of them, and the original states are deleted, as the old code left them.
"""
import copy
from unittest.mock import patch, AsyncMock

import pytest

from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.authority_organization_dao import AuthorityOrganizationDAO
from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.models.agent_identifiers import PersonIdentifier
from app.models.authority_organization_state import AuthorityOrganizationState
from app.models.change import Change, TargetType
from app.models.document import Document
from app.models.people import Person
from app.models.source_records import SourceRecord
from app.services.authority_organizations.shared_authority_state_repair_service import \
    SharedAuthorityStateRepairService
from app.services.changes.change_service import ChangeService
from app.services.documents.document_service import DocumentService
from app.services.source_records.source_record_service import SourceRecordService

AUT = "http://id.loc.gov/vocabulary/relators/aut"
SHARED_UID = "shared-state-test"

# contributor source identifier -> name of its affiliation, without identifiers
AFFILIATION_NAMES = {
    "100001": "Laboratoire Alpha",
    "100002": "Institut Beta",
    "100003": "Laboratoire Alpha",
}


@pytest.fixture(name="mocked_document_updated_signal")
def mocked_document_updated_signal_fixture():
    """Mock the `document_updated` signal."""
    with patch("app.signals.document_updated.send_async", new_callable=AsyncMock) as mocked_signal:
        yield mocked_signal


async def _create_name_only_document(json_data: dict, person: Person,
                                     identifier_used: PersonIdentifier,
                                     suffix: str = "") -> Document:
    data = copy.deepcopy(json_data)
    if suffix:
        data["source_identifier"] = f"hal-0000000{suffix}"
        data["identifiers"] = [{"type": "hal", "value": f"hal-0000000{suffix}"}]
        data["titles"] = [{"value": f"Un autre chapitre {suffix}", "language": "fr"}]
    for contribution in data["contributions"]:
        source_identifier = contribution["contributor"]["source_identifier"]
        name = AFFILIATION_NAMES.get(source_identifier)
        contribution["affiliations"] = [] if name is None else [{
            "source": "hal",
            "source_identifier": f"name-only-{source_identifier}",
            "name": name,
            "type": "laboratory",
            "identifiers": [],
        }]
    record = SourceRecord(**data)
    service = SourceRecordService()
    await service.create_source_record(
        source_record=record, harvested_for=person, identifier_used=identifier_used)
    document_dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(Document)
    document = await document_dao.get_document_by_source_record_uid(record.uid)
    assert document is not None
    return document


@pytest.fixture(name="name_only_affiliations_document")
async def name_only_affiliations_document_fixture(
        test_app,  # pylint: disable=unused-argument
        hal_chapter_a_source_record_json_data: dict,
        persisted_person_a_pydantic_model: Person,
        default_identifier_used: PersonIdentifier,
        mocked_document_updated_signal,  # pylint: disable=unused-argument
) -> Document:
    """A document whose contributors are affiliated to organisations without identifiers."""
    return await _create_name_only_document(
        hal_chapter_a_source_record_json_data, persisted_person_a_pydantic_model,
        default_identifier_used)


async def _run(query: str, **params) -> list[dict]:
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return await result.data()


async def _damage_graph() -> None:
    """Merge every state without identifiers into one shared state, as the old code did."""
    await _run(
        "CREATE (:AuthorityOrganization:AuthorityOrganizationState {uid: $uid, "
        "identifier_signature: $signature, normalized_name: 'laboratoirealpha', "
        "display_names: ['Laboratoire Alpha'], type: 'organization', type_origin: 'harvest', "
        "source_organization_uids: [], excluded_identifiers: []})",
        uid=SHARED_UID, signature=AuthorityOrganizationDAO.compute_identifier_signature([]))
    await _run(
        "MATCH (c:Contribution)-[r:HAS_AFFILIATION_STATEMENT]->(s:AuthorityOrganizationState) "
        "WHERE NOT (s)-[:HAS_IDENTIFIER]->() AND s.uid <> $uid "
        "MATCH (shared:AuthorityOrganizationState {uid: $uid}) "
        "MERGE (c)-[:HAS_AFFILIATION_STATEMENT]->(shared) DELETE r", uid=SHARED_UID)
    await _run(
        "MATCH (s:AuthorityOrganizationState) "
        "WHERE NOT (s)-[:HAS_IDENTIFIER]->() AND s.uid <> $uid DETACH DELETE s",
        uid=SHARED_UID)


async def _affiliations_by_contributor(document_uid: str) -> dict[str, list[tuple]]:
    """contributor display name -> sorted (state uid, normalized name) of its affiliations"""
    rows = await _run(
        "MATCH (:Document {uid: $uid})-[:HAS_CONTRIBUTION]->(c:Contribution)"
        "<-[:HAS_CONTRIBUTION]-(p:Person) "
        "OPTIONAL MATCH (c)-[:HAS_AFFILIATION_STATEMENT]->(o:AuthorityOrganization) "
        "RETURN p.display_name AS person, collect([o.uid, o.normalized_name]) AS orgs",
        uid=document_uid)
    return {r["person"]: sorted(tuple(o) for o in r["orgs"] if o[0] is not None)
            for r in rows}


async def _shared_state_exists() -> bool:
    rows = await _run("MATCH (o:AuthorityOrganizationState {uid: $uid}) RETURN o.uid AS uid",
                      uid=SHARED_UID)
    return bool(rows)


def _dao() -> AuthorityOrganizationDAO:
    return AbstractDAOFactory().get_dao_factory("neo4j").get_dao(AuthorityOrganizationState)


@pytest.mark.asyncio
async def test_no_shared_state_nothing_to_repair(
        name_only_affiliations_document: Document) -> None:
    """
    GIVEN a sound graph, with name-keyed states for organisations without identifiers
    WHEN the repair is run
    THEN it reports nothing to repair and the affiliations are unchanged
    """
    before = await _affiliations_by_contributor(name_only_affiliations_document.uid)

    report = await SharedAuthorityStateRepairService().repair()

    assert report.nothing_to_repair
    assert await _affiliations_by_contributor(name_only_affiliations_document.uid) == before


@pytest.mark.asyncio
async def test_dry_run_reports_and_writes_nothing(
        name_only_affiliations_document: Document) -> None:
    """
    GIVEN a shared state affiliated to 3 contributions of one document
    WHEN the repair is run with dry run
    THEN it reports 3 contributions and 1 document, and the graph is unchanged
    """
    await _damage_graph()
    before = await _affiliations_by_contributor(name_only_affiliations_document.uid)

    report = await SharedAuthorityStateRepairService().repair(dry_run=True)

    assert report.state_uid == SHARED_UID
    assert not report.already_set_aside
    assert report.contribution_count == 3
    assert report.document_uids == [name_only_affiliations_document.uid]
    assert report.foreign_relations == {"HAS_AFFILIATION_STATEMENT": 3}
    assert report.recomputed == 0
    assert await _affiliations_by_contributor(name_only_affiliations_document.uid) == before
    states = await _dao().find_shared_authority_organization_states()
    assert [(s["uid"], s["set_aside"]) for s in states] == [(SHARED_UID, False)]


@pytest.mark.asyncio
async def test_each_affiliation_gets_its_own_state(
        name_only_affiliations_document: Document) -> None:
    """
    GIVEN a shared state named 'Laboratoire Alpha', affiliated to contributions whose source
          organisations are named 'Laboratoire Alpha', 'Institut Beta' and 'Laboratoire Alpha'
    WHEN the repair is run
    THEN each contribution is affiliated to the state matching its source organisation's name,
         exactly two such states exist, none is the shared state, which is deleted
    """
    await _damage_graph()

    report = await SharedAuthorityStateRepairService().repair()

    assert report.recomputed == 1
    assert not report.failed_document_uids
    assert report.deleted
    assert not await _shared_state_exists()
    affiliations = await _affiliations_by_contributor(name_only_affiliations_document.uid)
    alpha = affiliations["Alice Dupont"]
    beta = affiliations["Jean Martin"]
    assert [name for _, name in alpha] == ["laboratoirealpha"]
    assert [name for _, name in beta] == ["institutbeta"]
    assert affiliations["Charlie Bernard"] == alpha
    assert alpha[0][0] != SHARED_UID
    assert len(await _dao().get_states_by_normalized_name("laboratoirealpha")) == 1
    assert len(await _dao().get_states_by_normalized_name("institutbeta")) == 1


@pytest.mark.asyncio
async def test_affiliation_set_from_sovisuplus_is_replayed(
        name_only_affiliations_document: Document,
        persisted_person_a_pydantic_model: Person) -> None:
    """
    GIVEN a document whose latest contributions change affiliates a contribution to an
          organisation, and whose contribution is affiliated to the shared state
    WHEN the repair is run
    THEN the contribution's affiliations are those of the change, none points to the shared state
    """
    document_uid = name_only_affiliations_document.uid
    person = persisted_person_a_pydantic_model
    await ChangeService().create_and_apply_change(Change(
        uid="sovisuplus:c1", target_uid=document_uid, target_type=TargetType.DOCUMENT,
        person_uid="local-user1", application="sovisuplus", id="c1", action_type="UPDATE",
        path="contributions",
        parameters={"contributions": [{
            "rank": 0, "roles": [AUT],
            "person": {"uid": person.uid, "displayName": person.display_name,
                       "identifiers": []},
            "affiliations": [{"hal": "2001", "idref": None, "ror": None, "isni": None,
                              "nns": None, "wikidata": None, "name": "Université Anonyme",
                              "label": "Université Anonyme", "acronym": None,
                              "type": "institution"}],
        }]},
        timestamp="2026-01-01T09:00:00Z"))
    expected = await _affiliations_by_contributor(document_uid)
    assert len(expected) == 1
    await _damage_graph()
    await _run("MATCH (:Document {uid: $doc})-[:HAS_CONTRIBUTION]->(c:Contribution) "
               "MATCH (shared:AuthorityOrganizationState {uid: $uid}) "
               "MERGE (c)-[:HAS_AFFILIATION_STATEMENT]->(shared)",
               doc=document_uid, uid=SHARED_UID)

    report = await SharedAuthorityStateRepairService().repair()

    assert report.recomputed == 1
    assert report.deleted
    assert await _affiliations_by_contributor(document_uid) == expected


@pytest.mark.asyncio
async def test_shared_state_with_unexpected_relation_is_kept(
        name_only_affiliations_document: Document) -> None:  # pylint: disable=unused-argument
    """
    GIVEN a shared state that also provides a funding
    WHEN the repair is run
    THEN its affiliation links are removed, it is kept, and a PROVIDES relation is reported
    """
    await _damage_graph()
    await _run("MATCH (o:AuthorityOrganizationState {uid: $uid}) "
               "CREATE (o)-[:PROVIDES {position: 'main'}]->(:Funding {uid: 'funding-1'})",
               uid=SHARED_UID)

    report = await SharedAuthorityStateRepairService().repair()

    assert not report.deleted
    assert report.remaining_relations == {"PROVIDES": 1}
    assert await _shared_state_exists()
    links = await _run("MATCH (:AuthorityOrganizationState {uid: $uid})"
                       "<-[r:HAS_AFFILIATION_STATEMENT]-() RETURN count(r) AS n",
                       uid=SHARED_UID)
    assert links[0]["n"] == 0


@pytest.mark.asyncio
async def test_repair_resumes_after_state_was_set_aside(
        name_only_affiliations_document: Document) -> None:
    """
    GIVEN a shared state already set aside by an interrupted run, still affiliated to
          contributions of one document
    WHEN the repair is run
    THEN the document is recomputed and the state is deleted
    """
    await _damage_graph()
    await _dao().set_authority_organization_state_aside(SHARED_UID)

    report = await SharedAuthorityStateRepairService().repair()

    assert report.already_set_aside
    assert report.document_uids == [name_only_affiliations_document.uid]
    assert report.recomputed == 1
    assert report.deleted
    assert not await _shared_state_exists()
    assert (await SharedAuthorityStateRepairService().repair()).nothing_to_repair


@pytest.mark.asyncio
async def test_failed_document_is_kept_and_retried_by_next_run(
        name_only_affiliations_document: Document,
        hal_chapter_a_source_record_json_data: dict,
        persisted_person_a_pydantic_model: Person,
        default_identifier_used: PersonIdentifier) -> None:
    """
    GIVEN a shared state affiliated to contributions of 2 documents
    WHEN the repair is run and the recompute of one document fails, then run again
    THEN the first run reports the failed document, keeps its links and the shared state;
         the second run recomputes only that document and deletes the shared state
    """
    other = await _create_name_only_document(
        hal_chapter_a_source_record_json_data, persisted_person_a_pydantic_model,
        default_identifier_used, suffix="2")
    failing_uid = name_only_affiliations_document.uid
    assert other.uid != failing_uid
    await _damage_graph()
    original = DocumentService.update_from_source_records

    async def _fail_for_one(self, _, document_uid, *args, **kwargs):
        if document_uid == failing_uid:
            raise RuntimeError("simulated recompute failure")
        return await original(self, _, document_uid, *args, **kwargs)

    with patch.object(DocumentService, "update_from_source_records", _fail_for_one):
        report = await SharedAuthorityStateRepairService().repair()

    assert report.incomplete
    assert report.failed_document_uids == [failing_uid]
    assert report.recomputed == 1
    assert report.unlinked == 0
    assert not report.deleted
    assert report.remaining_relations == {"HAS_AFFILIATION_STATEMENT": 3}
    assert await _shared_state_exists()
    failing_affiliations = [orgs for orgs in
                            (await _affiliations_by_contributor(failing_uid)).values() if orgs]
    assert len(failing_affiliations) == 3
    assert all(orgs == [(SHARED_UID, None)] for orgs in failing_affiliations)

    report = await SharedAuthorityStateRepairService().repair()

    assert report.already_set_aside
    assert report.document_uids == [failing_uid]
    assert report.recomputed == 1
    assert not report.incomplete
    assert report.deleted
    assert not await _shared_state_exists()
