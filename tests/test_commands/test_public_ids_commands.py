import pytest

from tests.fixtures.public_identifier_fixtures import set_public_id, stored_public_id
from tests.fixtures.responsibility_fixtures import create_person

pytestmark = pytest.mark.usefixtures("constraints")

VALUE = "00000001-0000-4000-8000-000000000000"
REMINDER = ("people dispatch-all updated", "structures dispatch-all updated")


def _has_reminder(output: str) -> bool:
    return all(command in output for command in REMINDER)


async def test_assign_and_check(run_cli, director_uid, unit_uid):
    """Options restrict the assignment, and the check fails until it is complete"""
    for uid in (director_uid, unit_uid):
        await set_public_id(uid, None)

    result = await run_cli("public-ids", "assign", "--label", "Person", "--dry-run")
    assert result.exit_code == 0, result.stderr
    assert "Person: 1 " in result.stdout and "OrganizationUnit" not in result.stdout
    assert not _has_reminder(result.stdout)
    assert await stored_public_id(director_uid) is None

    result = await run_cli("public-ids", "assign", "--label", "Person", "--batch-size", "1")
    assert result.exit_code == 0, result.stderr
    assert "Person: 1 assigned" in result.stdout and _has_reminder(result.stdout)

    result = await run_cli("public-ids", "check")
    assert result.exit_code == 1
    assert "Person: 0 " in result.stdout and "OrganizationUnit: 1 " in result.stdout

    result = await run_cli("public-ids", "assign")
    assert "Person: 0 assigned" in result.stdout
    assert "OrganizationUnit: 1 assigned" in result.stdout
    await create_person("ext", "Ext", external=True)
    assert (await run_cli("public-ids", "check")).exit_code == 0


@pytest.mark.parametrize("args", [["--label", "Document"], ["--batch-size", "0"]])
async def test_assign_with_invalid_options(run_cli, args):
    """Typer refuses them"""
    assert (await run_cli("public-ids", "assign", *args)).exit_code == 2


async def test_export(run_cli, director_uid, tmp_path):
    """The file is written once"""
    path = tmp_path / "ids.csv"
    result = await run_cli("public-ids", "export", "--output", str(path))
    assert result.exit_code == 0, result.stderr
    assert "Person: 1 exported" in result.stdout and "confidential" in result.stdout
    content = path.read_text(encoding="utf8")
    assert director_uid in content

    result = await run_cli("public-ids", "export", "--output", str(path))
    assert result.exit_code == 1
    assert "already exists" in result.stderr
    assert path.read_text(encoding="utf8") == content


async def test_import(run_cli, director_uid, tmp_path):
    """Refusals and failures exit with status 1, unknown uids do not"""
    path = tmp_path / "ids.csv"
    path.write_text(f"label,uid,public_id\nPerson,{director_uid},{VALUE}\n"
                    "Person,local-gone,00000002-0000-4000-8000-000000000000\n", encoding="utf8")

    result = await run_cli("public-ids", "import", str(path))
    assert result.exit_code == 1
    assert director_uid in result.stderr and "--replace" in result.stderr
    assert "local-gone" in result.stdout and _has_reminder(result.stdout)

    result = await run_cli("public-ids", "import", str(path), "--replace", "--dry-run")
    assert result.exit_code == 0, result.stderr
    assert "1 to write" in result.stdout and not _has_reminder(result.stdout)
    assert await stored_public_id(director_uid) != VALUE

    result = await run_cli("public-ids", "import", str(path), "--replace")
    assert result.exit_code == 0, result.stderr
    assert "1 written" in result.stdout and _has_reminder(result.stdout)
    assert await stored_public_id(director_uid) == VALUE

    await set_public_id(director_uid, None)
    await create_person("holder", "Holder")
    await set_public_id("local-holder", VALUE)
    result = await run_cli("public-ids", "import", str(path), "--replace")
    assert result.exit_code == 1
    assert "Nothing was imported" in result.stderr

    path.write_text("label,uid,public_id\nPerson,,\n", encoding="utf8")
    result = await run_cli("public-ids", "import", str(path))
    assert result.exit_code == 1
    assert "line 2" in result.stderr
