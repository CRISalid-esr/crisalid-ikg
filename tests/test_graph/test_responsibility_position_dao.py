import pytest

from app.errors.responsibility_error import ResponsibilityConfigurationError
from app.models.responsibility_positions import GenericPositionCode, ResponsibilityPosition
from app.services.responsibilities.responsibility_service import ResponsibilityService
from tests.fixtures.responsibility_fixtures import create_responsibility, get_dao, run_query, \
    run_setup

GENERIC_CODES = {code.value for code in GenericPositionCode}


def _entries(**labels_by_code: str) -> str:
    """Content of a file; codes are written GENERIC__LOCAL, labels LANG=TEXT;LANG=TEXT"""
    lines = ["positions:"]
    for code, labels in labels_by_code.items():
        generic_code, _, local_code = code.partition("__")
        lines.append(f"  - generic_code: {generic_code}")
        if local_code:
            lines.append(f"    local_code: {local_code}")
        lines.append("    labels:")
        for label in labels.split(";"):
            language, _, text = label.partition("=")
            lines.append(f"      {language}: \"{text}\"")
    return "\n".join(lines)


async def _positions() -> dict[str, dict[str, str]]:
    return {
        position.code: {label.language: label.value for label in position.labels}
        for position in await get_dao(ResponsibilityPosition).get_all()
    }


async def _refresh() -> dict[str, str]:
    """Refresh positions; return the status of those created or changed"""
    statuses = await ResponsibilityService().refresh_positions()
    return {code: status.value for code, status in statuses.items()
            if status.value != "UNCHANGED"}


async def test_constraints_exist():
    """Uids of responsibilities and codes of positions are unique"""
    await run_setup()
    rows = await run_query(
        "SHOW CONSTRAINTS YIELD labelsOrTypes, properties, type "
        "WHERE type IN ['UNIQUENESS', 'NODE_PROPERTY_UNIQUENESS'] "
        "RETURN labelsOrTypes[0] AS label, properties")
    assert {"label": "Responsibility", "properties": ["uid"]} in rows
    assert {"label": "ResponsibilityPosition", "properties": ["code"]} in rows


async def test_initial_loading_of_defaults():
    """
    Given a graph without positions, and no institution file
    When the setup runs
    Then each generic code is a position with a French and an English label
    """
    await run_setup()
    positions = await _positions()
    assert set(positions) == GENERIC_CODES
    assert all(set(labels) == {"fr", "en"} for labels in positions.values())
    nodes = await run_query(
        "MATCH (p:ResponsibilityPosition)-[:HAS_LABEL]->"
        "(l:Literal {type: 'responsibility_position_label', language: 'en'}) "
        "WHERE p.code IN ['D30', 'FUNC_ADMIN'] AND NOT l:Embeddable "
        "RETURN properties(p) AS position ORDER BY p.code")
    assert [node["position"] for node in nodes] == [
        {"code": "D30", "generic_code": "D30", "category": "organizational"},
        {"code": "FUNC_ADMIN", "generic_code": "FUNC_ADMIN", "category": "access_control"},
    ]


async def test_initial_loading_with_institution_file(positions_file):
    """Local positions and overridden labels are loaded on top of the defaults"""
    positions_file(_entries(P10__VP_RECHERCHE="fr=VP Recherche", D30="fr=Directeur/Directrice"))
    await run_setup()
    positions = await _positions()
    assert set(positions) == GENERIC_CODES | {"P10/VP_RECHERCHE"}
    assert positions["D30"] == {"fr": "Directeur/Directrice"}
    assert set(positions["J60"]) == {"fr", "en"}
    nodes = await run_query(
        "MATCH (p:ResponsibilityPosition {local_code: 'VP_RECHERCHE'}) "
        "RETURN properties(p) AS position")
    assert nodes == [{"position": {
        "code": "P10/VP_RECHERCHE", "generic_code": "P10", "local_code": "VP_RECHERCHE",
        "category": "organizational"}}]


async def test_restart_changes_nothing(positions_file):
    """
    Given a graph with positions, and a file that has changed since
    When the setup runs again
    Then positions and labels are unchanged, even if the file is invalid
    """
    await run_setup()
    before = await _positions()
    positions_file(_entries(P10__VP_RECHERCHE="fr=VP Recherche", D30="fr=Autre"))
    await run_setup()
    assert await _positions() == before
    positions_file("positions: [")
    await run_setup()
    assert await _positions() == before


async def test_initial_loading_with_invalid_file(positions_file):
    """An invalid file makes the setup fail, and no position is written"""
    positions_file("positions:\n  - {generic_code: Z99, labels: {fr: A}}")
    with pytest.raises(ResponsibilityConfigurationError, match="Z99"):
        await run_setup()
    assert await _positions() == {}


async def test_refresh_applies_the_configuration(positions_file):
    """
    Given positions already loaded
    When positions and labels change in the file and positions are refreshed
    Then missing positions are created, labels match the file, and literals are kept
    """
    await run_setup()
    positions_file(_entries(
        P10__VP_RECHERCHE="fr=VP Recherche;es=Vicerrector", D30="fr=Directeur"))
    assert await _refresh() == {"P10/VP_RECHERCHE": "CREATED", "D30": "UPDATED"}
    positions = await _positions()
    assert positions["D30"] == {"fr": "Directeur"}

    positions_file(_entries(P10__VP_RECHERCHE="fr=VP Recherche", D30="fr=Directeur"))
    assert await _refresh() == {"P10/VP_RECHERCHE": "UPDATED"}
    assert (await _positions())["P10/VP_RECHERCHE"] == {"fr": "VP Recherche"}
    assert await run_query("MATCH (l:Literal {value: 'Vicerrector'}) RETURN l.language AS lang"
                           ) == [{"lang": "es"}]


async def test_refresh_without_change(positions_file):
    """A second refresh changes nothing"""
    positions_file(_entries(P10__VP_RECHERCHE="fr=VP Recherche"))
    await run_setup()
    before = await _positions()
    assert await _refresh() == {}
    assert await _positions() == before


@pytest.mark.parametrize("content", [
    _entries(P10__VP_RECHERCHE="fr=A") + _entries(P10__VP_RECHERCHE="fr=B")[10:],
    "positions: [",
])
async def test_refresh_with_invalid_file(positions_file, content):
    """A refresh with an invalid file fails, and the graph is unchanged"""
    await run_setup()
    before = await _positions()
    path = positions_file(content)
    with pytest.raises(ResponsibilityConfigurationError, match=path):
        await _refresh()
    assert await _positions() == before


async def test_position_dropped_from_the_file(
        positions_file, director_uid, university_uid):
    """
    Given a responsibility with a local position
    When this position is no longer in the file, and the setup and a refresh run
    Then the position and the responsibility are unchanged
    """
    positions_file(_entries(P10__VP_RECHERCHE="fr=VP Recherche"))
    await run_setup()
    responsibility = await create_responsibility(
        director_uid, university_uid, "P10/VP_RECHERCHE")
    positions_file("positions: []")
    await run_setup()
    assert await _refresh() == {}
    assert (await _positions())["P10/VP_RECHERCHE"] == {"fr": "VP Recherche"}
    assert await ResponsibilityService().get(responsibility.uid) == responsibility


@pytest.mark.usefixtures("responsibility_positions")
async def test_positions_fixture():
    """The fixture used by other tests loads the generic and two local positions"""
    positions = await _positions()
    assert "D30" in positions
    assert {"P10/VP_RECHERCHE", "D30/DIR_LABO"} <= set(positions)
