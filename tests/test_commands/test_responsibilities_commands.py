import json
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from app.models.responsibilities import Responsibility
from app.services.people.people_service import PeopleService
from tests.fixtures.responsibility_fixtures import create_responsibility, get_dao, run_query

pytestmark = pytest.mark.usefixtures("responsibility_positions")


async def _get(uid: str) -> Responsibility:
    return await get_dao(Responsibility).get(uid)


async def _count() -> int:
    return (await run_query("MATCH (r:Responsibility) RETURN count(r) AS count"))[0]["count"]


async def test_create(run_cli, director_uid, unit_uid):
    """The uid of the responsibility is printed"""
    result = await run_cli(
        "responsibilities", "create", "--person-identifier", "orcid:0000-0001-2345-6789",
        "--organization-identifier", "local:U123", "--position", "D30",
        "--start", "2025-01-01", "--label", "fr:Direction : par intérim", "--label", "en:Acting")
    assert result.exit_code == 0, result.stderr
    created = await _get(result.stdout.strip())
    assert (created.person.uid, created.organization.uid) == (director_uid, unit_uid)
    assert (created.start_date, created.end_date) == (date(2025, 1, 1), None)
    assert created.source == "cli"
    assert {label.language: label.value for label in created.labels} == {
        "fr": "Direction : par intérim", "en": "Acting"}


@pytest.mark.usefixtures("director_uid", "unit_uid")
@pytest.mark.parametrize("args, reason", [
    (["--person-uid", "local-jdoe", "--organization-uid", "local-U123", "--position", "P00"],
     "P00 does not apply"),
    (["--person-uid", "local-x", "--organization-uid", "local-U123", "--position", "D30"],
     "local-x"),
    (["--person-uid", "local-jdoe", "--position", "D30"], "organisation"),
    (["--person-uid", "local-jdoe", "--person-identifier", "local:jdoe",
      "--organization-uid", "local-U123", "--position", "D30"], "exclusive"),
    (["--person-identifier", "jdoe", "--organization-uid", "local-U123", "--position", "D30"],
     "TYPE:VALUE"),
    (["--person-uid", "local-jdoe", "--organization-uid", "local-U123", "--position", "D30",
      "--label", "Direction"], "LANG:TEXT"),
])
async def test_refused_creation(run_cli, args, reason):
    """The reason is printed, the exit status is not zero, and nothing is written"""
    result = await run_cli("responsibilities", "create", *args)
    assert result.exit_code == 1
    assert reason in result.stderr
    assert result.stdout == ""
    assert await _count() == 0


async def test_creation_whose_event_fails(run_cli, director_uid, unit_uid):
    """The failure is reported, with the uid of the responsibility written"""
    with patch.object(PeopleService, "signal_person_updated",
                      AsyncMock(side_effect=ConnectionError("down"))):
        result = await run_cli(
            "responsibilities", "create", "--person-uid", director_uid,
            "--organization-uid", unit_uid, "--position", "D30")
    assert result.exit_code == 2
    uid = (await run_query("MATCH (r:Responsibility) RETURN r.uid AS uid"))[0]["uid"]
    assert uid in result.stderr
    assert f"people dispatch-event updated {director_uid}" in result.stderr


async def test_update(run_cli, director_uid, unit_uid):
    """Each option changes its own field"""
    uid = (await create_responsibility(director_uid, unit_uid, "D30", start="2025-01-01")).uid

    result = await run_cli("responsibilities", "update", uid, "--end", "2026-08-31",
                           "--label", "fr:Un", "--label", "en:One", "--position", "J60")
    assert result.exit_code == 0, result.stderr
    updated = await _get(uid)
    assert (updated.start_date, updated.end_date) == (date(2025, 1, 1), date(2026, 8, 31))
    assert updated.position.code == "J60"
    assert len(updated.labels) == 2

    result = await run_cli("responsibilities", "update", uid, "--clear-start", "--clear-end",
                           "--remove-label", "fr")
    assert result.exit_code == 0, result.stderr
    updated = await _get(uid)
    assert (updated.start_date, updated.end_date) == (None, None)
    assert [label.value for label in updated.labels] == ["One"]
    assert updated.position.code == "J60"


@pytest.mark.parametrize("args, reason", [
    (["--start", "2025-01-01", "--clear-start"], "exclusive"),
    (["--end", "2025-01-01", "--clear-end"], "exclusive"),
    (["--end", "2020-01-01"], "after the end date"),
    ([], "Nothing to change"),
])
async def test_refused_update(run_cli, director_uid, unit_uid, args, reason):
    """The responsibility is unchanged"""
    created = await create_responsibility(director_uid, unit_uid, "D30", start="2025-01-01")
    result = await run_cli("responsibilities", "update", created.uid, *args)
    assert result.exit_code == 1
    assert reason in result.stderr
    assert await _get(created.uid) == created


async def test_delete(run_cli, director_uid, unit_uid):
    """A responsibility can be deleted once"""
    uid = (await create_responsibility(director_uid, unit_uid, "D30")).uid
    assert (await run_cli("responsibilities", "delete", uid)).exit_code == 0
    assert await _count() == 0
    result = await run_cli("responsibilities", "delete", uid)
    assert result.exit_code == 1
    assert "not found" in result.stderr


async def test_show(run_cli, director_uid, unit_uid):
    """A responsibility is shown as a table or as JSON"""
    uid = (await create_responsibility(director_uid, unit_uid, "D30")).uid
    table = await run_cli("responsibilities", "show", uid)
    assert table.exit_code == 0
    for expected in (uid, "Jane Doe", unit_uid, "D30"):
        assert expected in table.stdout
    content = json.loads((await run_cli("responsibilities", "show", uid, "--json")).stdout)
    assert content["uid"] == uid
    assert (await run_cli("responsibilities", "show", "unknown")).exit_code == 1


async def test_list(run_cli, director_uid, unit_uid, university_uid):
    """Listings are filtered by the options, as a table or as JSON"""
    today = date.today()
    current = await create_responsibility(
        director_uid, unit_uid, "D30/DIR_LABO", end=today.isoformat())
    former = await create_responsibility(
        director_uid, unit_uid, "D30", end=(today - timedelta(days=1)).isoformat())
    admin = await create_responsibility(director_uid, university_uid, "FUNC_ADMIN")

    async def _list(*args: str) -> set[str]:
        result = await run_cli("responsibilities", "list", "--json", *args)
        assert result.exit_code == 0, result.stderr
        return {item["uid"] for item in json.loads(result.stdout)}

    assert await _list() == {current.uid, former.uid, admin.uid}
    assert await _list("--organization-type", "ResearchUnit", "--generic-code", "D30",
                       "--current") == {current.uid}
    assert await _list("--at", (today - timedelta(days=1)).isoformat(),
                       "--organization-identifier", "local:U123") == {current.uid, former.uid}
    assert await _list("--category", "access_control", "--person-uid", director_uid
                       ) == {admin.uid}
    assert await _list("--position", "D30") == {former.uid}

    table = await run_cli("responsibilities", "list")
    assert table.exit_code == 0
    assert current.uid in table.stdout

    result = await run_cli("responsibilities", "list", "--json", "--position", "D30/DIR_LABO")
    item = json.loads(result.stdout)[0]
    assert item["person"] == {"uid": director_uid, "display_name": "Jane Doe"}
    assert item["organization"]["uid"] == unit_uid
    assert item["position"]["code"] == "D30/DIR_LABO"
    assert item["end_date"] == today.isoformat()
    assert item["start_date"] is None
    assert item["source"] == "cli"
    assert item["labels"] == []


@pytest.mark.parametrize("args", [
    ["--current", "--at", "2025-01-01"],
    ["--organization-type", "Laboratory"],
    ["--generic-code", "Z99"],
    ["--position", "P10/UNKNOWN"],
    ["--person-uid", "local-unknown"],
])
async def test_refused_listing(run_cli, args):
    """Unknown or exclusive criteria are errors"""
    result = await run_cli("responsibilities", "list", *args)
    assert result.exit_code != 0
    assert result.stderr


async def test_empty_listing(run_cli):
    """No result is not an error"""
    result = await run_cli("responsibilities", "list", "--json")
    assert (result.exit_code, json.loads(result.stdout)) == (0, [])


async def test_positions_list(run_cli):
    """Positions are listed as they are in the graph"""
    result = await run_cli("responsibilities", "positions", "list", "--json")
    positions = {position["code"]: position for position in json.loads(result.stdout)}
    assert positions["P10/VP_RECHERCHE"] == {
        "code": "P10/VP_RECHERCHE", "category": "organizational", "generic_code": "P10",
        "local_code": "VP_RECHERCHE",
        "labels": [{"value": "Vice-président/Vice-présidente Recherche", "language": "fr"}]}
    table = await run_cli("responsibilities", "positions", "list")
    assert "FUNC_ADMIN" in table.stdout


async def test_positions_refresh(run_cli, positions_file):
    """Created and changed positions are printed; an invalid file is an error"""
    positions_file("""
positions:
  - {generic_code: P10, local_code: VP_NUMERIQUE, labels: {fr: "VP Numérique"}}
  - {generic_code: D30, labels: {fr: "Directeur ou directrice"}}
""")
    result = await run_cli("responsibilities", "positions", "refresh")
    assert result.exit_code == 0, result.stderr
    assert sorted(result.stdout.splitlines()) == ["D30 changed", "P10/VP_NUMERIQUE created"]

    result = await run_cli("responsibilities", "positions", "refresh")
    assert result.exit_code == 0
    assert "D30" not in result.stdout

    path = positions_file("positions:\n  - {generic_code: Z99, labels: {fr: A}}")
    result = await run_cli("responsibilities", "positions", "refresh")
    assert result.exit_code == 1
    assert path in result.stderr and "Z99" in result.stderr
