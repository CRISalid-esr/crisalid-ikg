import json

import pytest

from tests.fixtures.responsibility_fixtures import create_organization, create_person


async def test_find_people_by_name(run_cli, director_uid):
    """Only the internal person is listed"""
    external_uid = await create_person("ext", "Jane Doe", external=True)
    table = await run_cli("people", "find", "--name", "doe")
    assert table.exit_code == 0, table.stderr
    assert director_uid in table.stdout
    assert external_uid not in table.stdout
    result = await run_cli("people", "find", "--name", "doe", "--json")
    people = json.loads(result.stdout)
    assert [person["uid"] for person in people] == [director_uid]
    assert people[0]["display_name"] == "Jane Doe"
    assert {"type": "orcid", "value": "0000-0001-2345-6789"} in people[0]["identifiers"]


async def test_find_people_by_identifier(run_cli, director_uid):
    """External persons sharing the identifier are left out"""
    await create_person("ext", "Jane Doe", external=True, orcid="0000-0001-2345-6789")
    result = await run_cli(
        "people", "find", "--identifier", "orcid:0000-0001-2345-6789", "--json")
    assert [person["uid"] for person in json.loads(result.stdout)] == [director_uid]


async def test_find_people_with_special_characters(run_cli):
    """The name is not read as a query"""
    result = await run_cli("people", "find", "--name", "O'Neil (Anne-Marie)")
    assert result.exit_code == 0, result.stderr


async def test_find_structures_by_name(run_cli, unit_uid):
    """Part of a name is enough, case is ignored, and a type restricts the results"""
    team_uid = await create_organization("Team", "Histoire des ports", local="T1")

    async def _find(*args: str) -> set[str]:
        result = await run_cli("structures", "find", "--json", *args)
        assert result.exit_code == 0, result.stderr
        return {structure["uid"] for structure in json.loads(result.stdout)}

    assert await _find("--name", "HISTOIRE") == {unit_uid, team_uid}
    assert await _find("--name", "histoire", "--type", "Team") == {team_uid}
    assert await _find("--name", "ch") == {unit_uid}
    assert await _find("--acronym", "chm") == {unit_uid}
    assert await _find("--acronym", "ch") == set()
    assert await _find("--identifier", "local:U123") == {unit_uid}
    assert await _find("--identifier", "local:U123", "--type", "Team") == set()

    table = await run_cli("structures", "find", "--name", "maritime")
    for expected in (unit_uid, "ResearchUnit", "CHM", "local:U123"):
        assert expected in table.stdout


async def test_institution_known_twice(run_cli, university_uid, external_university_uid):
    """Both institutions are listed, and the external one is marked"""
    result = await run_cli("structures", "find", "--identifier", "uai:0123456X", "--json")
    assert {item["uid"]: item["external"] for item in json.loads(result.stdout)} == {
        university_uid: False, external_university_uid: True}
    table = await run_cli("structures", "find", "--identifier", "uai:0123456X")
    lines = {line.split()[0]: line for line in table.stdout.splitlines()}
    assert "external" in lines[external_university_uid]
    assert "external" not in lines[university_uid]


@pytest.mark.parametrize("command", ["people", "structures"])
async def test_no_match(run_cli, command):
    """No result is an empty array and not an error"""
    result = await run_cli(command, "find", "--name", "nobody", "--json")
    assert (result.exit_code, json.loads(result.stdout)) == (0, [])


@pytest.mark.parametrize("args, reason", [
    (["people", "find", "--identifier", "foo:123"], "foo"),
    (["structures", "find", "--identifier", "foo:123"], "foo"),
    (["structures", "find", "--name", "a", "--type", "Laboratory"], "Laboratory"),
    (["people", "find"], "--name"),
    (["people", "find", "--name", " "], "--name"),
    (["structures", "find"], "--name"),
    (["structures", "find", "--type", "Team"], "--name"),
    (["structures", "find", "--name", "a", "--acronym", "b"], "--name"),
])
async def test_invalid_lookup(run_cli, args, reason):
    """Unknown types and missing criteria are errors"""
    result = await run_cli(*args)
    assert result.exit_code != 0
    assert reason in result.stderr
