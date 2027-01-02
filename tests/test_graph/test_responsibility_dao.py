from datetime import date

import pytest

from app.errors.not_found_error import NotFoundError
from app.models.literal import Literal
from app.models.organization_types import OrganizationUnitLabel
from app.models.lookups.responsibility_criteria import ResponsibilityCriteria
from app.models.responsibilities import Responsibility
from app.models.responsibility_positions import ResponsibilityPosition
from tests.fixtures.responsibility_fixtures import create_organization, create_person, \
    get_dao, run_query

pytestmark = pytest.mark.usefixtures("responsibility_positions")

UID = "00000000-0000-4000-8000-00000000000{}"


# pylint: disable-next=too-many-arguments, too-many-positional-arguments
async def _create(index: int, person_uid: str, organization_uid: str, position: str = "D30",
                  start: date | None = None, end: date | None = None,
                  labels: list[Literal] | None = None) -> Responsibility:
    generic_code, _, local_code = position.partition("/")
    responsibility = Responsibility(
        uid=UID.format(index),
        person={"uid": person_uid},
        organization={"uid": organization_uid},
        position=ResponsibilityPosition(
            generic_code=generic_code, local_code=local_code or None),
        start_date=start, end_date=end, source="cli", labels=labels or [])
    await get_dao(Responsibility).create(responsibility)
    return responsibility


async def _find(**criteria) -> set[int]:
    """Indexes of the responsibilities found"""
    found = await get_dao(Responsibility).find(ResponsibilityCriteria(**criteria))
    return {int(responsibility.uid[-1]) for responsibility in found}


async def test_created_node(director_uid, unit_uid):
    """
    When a responsibility is created
    Then the node has the expected labels, properties and relationships
    """
    await _create(1, director_uid, unit_uid, start=date(2025, 1, 1))
    rows = await run_query(
        "MATCH (p:Person {uid: 'local-jdoe'})-[:HAS_RESPONSIBILITY]->(r)-[:HAS_TARGET]->"
        "(o:OrganizationUnit {uid: 'local-U123'}) "
        "MATCH (r)-[:HAS_POSITION]->(position:ResponsibilityPosition) "
        "RETURN labels(r) AS labels, position.code AS code, properties(r) AS properties, "
        "valueType(r.start_date) AS date_type, valueType(r.created_at) AS timestamp_type")
    assert len(rows) == 1
    assert set(rows[0]["labels"]) == {"Involvement", "Responsibility"}
    assert rows[0]["code"] == "D30"
    assert rows[0]["date_type"].startswith("DATE")
    assert rows[0]["timestamp_type"].startswith("ZONED DATETIME")
    properties = rows[0]["properties"]
    assert set(properties) == {"uid", "source", "start_date", "created_at", "updated_at"}
    assert properties["source"] == "cli"
    assert properties["start_date"].to_native() == date(2025, 1, 1)


async def test_get_hydrates_everything(director_uid, unit_uid):
    """A responsibility is read back with both ends, its position and its labels"""
    label = Literal(value="Direction par intérim", language="fr")
    await _create(1, director_uid, unit_uid, "D30/DIR_LABO", end=date(2026, 8, 31),
                  labels=[label])
    found = await get_dao(Responsibility).get(UID.format(1))
    assert found.person.display_name == "Jane Doe"
    assert found.organization.generic_type.value == "unit"
    assert found.organization.long_labels[0].value == "Centre d'histoire maritime"
    assert found.organization.short_labels[0].value == "CHM"
    assert found.position.code == "D30/DIR_LABO"
    assert found.position.labels[0].value == "Directeur/Directrice de laboratoire"
    assert (found.start_date, found.end_date) == (None, date(2026, 8, 31))
    assert found.labels == [label]
    assert found.created_at == found.updated_at
    assert await get_dao(Responsibility).get(UID.format(2)) is None


async def test_labels_are_literals(director_uid, unit_uid):
    """Labels are literals of their own type, not embeddable"""
    await _create(1, director_uid, unit_uid, "H40",
                  labels=[Literal(value="Chargé de mission sobriété", language="fr")])
    rows = await run_query(
        "MATCH (:Responsibility)-[:HAS_LABEL]->(l:Literal) "
        "RETURN properties(l) AS label, l:Embeddable AS embeddable")
    assert rows == [{"embeddable": False, "label": {
        "value": "Chargé de mission sobriété", "language": "fr",
        "type": "responsibility_label"}}]


async def test_create_with_missing_end(director_uid):
    """Nothing is written if the organisation does not exist"""
    with pytest.raises(NotFoundError):
        await _create(1, director_uid, "local-UNKNOWN")
    assert await run_query("MATCH (r:Responsibility) RETURN r") == []


async def test_update(director_uid, unit_uid):
    """
    When the position, dates and labels change
    Then the same node is updated, and its other properties and ends are unchanged
    """
    dao = get_dao(Responsibility)
    await _create(1, director_uid, unit_uid, start=date(2025, 1, 1), labels=[
        Literal(value="Ancien", language="fr"), Literal(value="Same", language="en")])
    node = "MATCH (r:Responsibility) RETURN elementId(r) AS id"
    before, before_id = await dao.get(UID.format(1)), await run_query(node)

    changed = before.model_copy(update={
        "position": ResponsibilityPosition(generic_code="J60"),
        "start_date": None,
        "end_date": date(2026, 8, 31),
        "labels": [Literal(value="Nouveau", language="fr"),
                   Literal(value="Same", language="en")],
    })
    await dao.update(changed)

    after = await dao.get(UID.format(1))
    assert await run_query(node) == before_id
    assert after.position.code == "J60"
    assert (after.start_date, after.end_date) == (None, date(2026, 8, 31))
    assert {label.language: label.value for label in after.labels} == {
        "fr": "Nouveau", "en": "Same"}
    assert after.updated_at > before.updated_at
    for name in ("person", "organization", "source", "created_at"):
        assert getattr(after, name) == getattr(before, name)


async def test_update_unknown(director_uid, unit_uid):
    """Updating a responsibility that is not in the graph fails"""
    created = await _create(1, director_uid, unit_uid)
    with pytest.raises(NotFoundError):
        await get_dao(Responsibility).update(created.model_copy(update={"uid": "unknown"}))


async def test_delete(director_uid, unit_uid):
    """
    When a responsibility is deleted
    Then only its node and relationships are removed, and both uids are returned
    """
    await _create(1, director_uid, unit_uid, labels=[Literal(value="Un", language="fr")])
    ends = await get_dao(Responsibility).delete(UID.format(1))
    assert ends == (director_uid, unit_uid)
    assert await run_query("MATCH (r:Responsibility) RETURN r") == []
    rows = await run_query(
        "MATCH (:Person {uid: 'local-jdoe'}), (:OrganizationUnit {uid: 'local-U123'}), "
        "(:ResponsibilityPosition {code: 'D30'}), (l:Literal {type: 'responsibility_label'}) "
        "RETURN l.value AS label")
    assert rows == [{"label": "Un"}]
    assert await get_dao(Responsibility).delete(UID.format(1)) is None


async def test_responsibility_that_lost_an_end(director_uid, unit_uid):
    """A responsibility whose person was deleted by hand is not listed, but can be deleted"""
    await _create(1, director_uid, unit_uid)
    await run_query("MATCH (p:Person {uid: $uid}) DETACH DELETE p", uid=director_uid)
    assert await _find() == set()
    assert await get_dao(Responsibility).delete(UID.format(1)) == (None, unit_uid)


async def test_search_criteria(director_uid, unit_uid, university_uid):
    """Criteria are combined, and a generic code includes its local positions"""
    other_uid = await create_person("asmith", "Alex Smith")
    faculty_uid = await create_organization(
        "InstitutionSubdivision", "Faculté des sciences", local="FAC")
    await _create(1, director_uid, unit_uid, "D30", start=date(2024, 1, 1))
    await _create(2, other_uid, unit_uid, "D30/DIR_LABO")
    await _create(3, other_uid, unit_uid, "D30", end=date(2020, 1, 1))
    await _create(4, other_uid, faculty_uid, "D30")
    await _create(5, director_uid, university_uid, "FUNC_ADMIN")

    assert await _find() == {1, 2, 3, 4, 5}
    assert await _find(person_uid=director_uid) == {1, 5}
    assert await _find(organization_uid=unit_uid) == {1, 2, 3}
    assert await _find(position_code="D30") == {1, 3, 4}
    assert await _find(generic_code="D30") == {1, 2, 3, 4}
    assert await _find(category="access_control") == {5}
    assert await _find(organization_label=OrganizationUnitLabel.INSTITUTION) == {5}
    assert await _find(organization_label=OrganizationUnitLabel.RESEARCH_UNIT,
                       generic_code="D30", at=date(2025, 6, 1)) == {1, 2}
    assert await _find(person_uid=other_uid, organization_uid=university_uid) == set()


async def test_period_bounds_are_inclusive(director_uid, unit_uid):
    """A responsibility is current on its first and last days"""
    await _create(1, director_uid, unit_uid, start=date(2025, 9, 1), end=date(2026, 8, 31))
    await _create(2, director_uid, unit_uid)
    assert await _find(at=date(2025, 8, 31)) == {2}
    assert await _find(at=date(2025, 9, 1)) == {1, 2}
    assert await _find(at=date(2026, 8, 31)) == {1, 2}
    assert await _find(at=date(2026, 9, 1)) == {2}
