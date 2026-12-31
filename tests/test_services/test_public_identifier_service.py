import os
import stat
from pathlib import Path

import pytest

from app.models.public_identifiers.public_identifier import PublicIdentifierLabel
from app.services.public_identifiers.public_identifier_service import PublicIdentifierService
from tests.fixtures.public_identifier_fixtures import is_uuid4, set_public_id, stored_public_id
from tests.fixtures.responsibility_fixtures import create_organization, create_person, run_query

pytestmark = pytest.mark.usefixtures("constraints")

PERSON = PublicIdentifierLabel.PERSON
UNIT = PublicIdentifierLabel.ORGANIZATION_UNIT


def _uuid(number: int) -> str:
    return f"{number:08x}-0000-4000-8000-000000000000"


@pytest.fixture(name="write_file")
def fixture_write_file(tmp_path):
    """Function writing an import file from its rows"""

    def _write(*rows: str, header: str = "label,uid,public_id") -> Path:
        path = tmp_path / "import.csv"
        path.write_text("\n".join([header, *rows]) + "\n", encoding="utf8")
        return path

    return _write


async def _create_without_value(*locals_: str) -> list[str]:
    uids = [await create_person(local, local) for local in locals_]
    for uid in uids:
        await set_public_id(uid, None)
    return uids


async def test_assign():
    """Only internal nodes without value get one, and a second run changes nothing"""
    service = PublicIdentifierService()
    missing = await _create_without_value("a", "b")
    kept = await create_person("c", "C")
    kept_value = await stored_public_id(kept)
    external = await create_person("d", "D", external=True)
    assert await service.count_missing() == {PERSON: 2, UNIT: 0}
    assert await service.assign() == {PERSON: 2, UNIT: 0}
    for uid in missing:
        assert is_uuid4(await stored_public_id(uid))
    assert await stored_public_id(kept) == kept_value
    assert await stored_public_id(external) is None
    assert await service.assign() == {PERSON: 0, UNIT: 0}
    assert await service.count_missing() == {PERSON: 0, UNIT: 0}


async def test_assign_by_batches_on_one_label():
    """All batches are run, on the requested label only"""
    service = PublicIdentifierService()
    uids = await _create_without_value(*"abcde")
    unit_uid = await create_organization("Team", "Équipe", local="T1")
    await set_public_id(unit_uid, None)
    assert await service.assign(PERSON, batch_size=2) == {PERSON: 5}
    assert len({await stored_public_id(uid) for uid in uids}) == 5
    assert await stored_public_id(unit_uid) is None
    with pytest.raises(ValueError, match="batch size"):
        await service.assign(batch_size=0)


async def test_export(tmp_path):
    """Internal nodes are exported, sorted, in a file that only its owner can read"""
    path = tmp_path / "ids.csv"
    uids = [await create_person("b", "B"), await create_person("a", "A")]
    unit_uid = await create_organization("Team", "Équipe", local="T1")
    await create_person("ext", "Ext", external=True)
    old_umask = os.umask(0)
    try:
        counts = await PublicIdentifierService().export_to_file(path)
    finally:
        os.umask(old_umask)
    assert counts == {PERSON: 2, UNIT: 1}
    assert path.read_text(encoding="utf8").splitlines() == [
        "label,uid,public_id",
        f"OrganizationUnit,{unit_uid},{await stored_public_id(unit_uid)}",
        f"Person,{uids[1]},{await stored_public_id(uids[1])}",
        f"Person,{uids[0]},{await stored_public_id(uids[0])}"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


async def test_export_refuses_existing_file(tmp_path):
    """The file is unchanged"""
    path = tmp_path / "ids.csv"
    path.write_text("original", encoding="utf8")
    with pytest.raises(ValueError, match="already exists"):
        await PublicIdentifierService().export_to_file(path)
    assert path.read_text(encoding="utf8") == "original"


@pytest.mark.parametrize("rows, messages", [
    ([f"Persons,local-b,{_uuid(1)}"], ["line 3", "unknown label"]),
    ([f"Person,,{_uuid(1)}"], ["line 3", "missing uid"]),
    (["Person,local-b,"], ["line 3", "missing public_id"]),
    (["Person,local-b"], ["line 3", "3 values expected"]),
    ([f"Person,local-b,{_uuid(171).upper()}"], ["line 3", "UUID"]),
    (["Person,local-b,00000001-0000-1000-8000-000000000000"], ["line 3", "UUID"]),
    ([f"Person,local-a,{_uuid(1)}"], ["lines 2, 3", "same uid"]),
    ([f"Person,local-b,{_uuid(1)}", f"Person,local-c,{_uuid(2)}",
      f"Person,local-d,{_uuid(9)}"], ["lines 2, 5", "same public_id"]),
])
async def test_invalid_files(write_file, rows, messages):
    """The faulty lines are named and nothing is written"""
    [uid] = await _create_without_value("a")
    path = write_file(f"Person,local-a,{_uuid(9)}", *rows)
    with pytest.raises(ValueError) as error:
        await PublicIdentifierService().import_from_file(path)
    for message in messages:
        assert message in str(error.value)
    assert await stored_public_id(uid) is None


async def test_unreadable_files(write_file, tmp_path):
    """A missing file and a wrong header are refused"""
    with pytest.raises(ValueError, match="Cannot read"):
        await PublicIdentifierService().import_from_file(tmp_path / "missing.csv")
    with pytest.raises(ValueError, match="line 1"):
        await PublicIdentifierService().import_from_file(write_file(header="uid,public_id"))


async def test_same_value_for_two_labels(write_file):
    """A value is unique for a label only"""
    [person_uid] = await _create_without_value("a")
    unit_uid = await create_organization("Team", "Équipe", local="T1")
    await set_public_id(unit_uid, None)
    await PublicIdentifierService().import_from_file(write_file(
        f"Person,{person_uid},{_uuid(1)}", f"OrganizationUnit,{unit_uid},{_uuid(1)}"))
    assert await stored_public_id(person_uid) == await stored_public_id(unit_uid) == _uuid(1)


async def test_import_on_nodes_without_value(write_file):
    """Values are set, unknown uids are reported, and a second import changes nothing"""
    service = PublicIdentifierService()
    [uid] = await _create_without_value("jdoe")
    path = write_file(f"Person,{uid},{_uuid(1)}", f"Person,local-gone,{_uuid(2)}")

    report = await service.import_from_file(path, dry_run=True)
    assert [row.uid for row in report.written] == [uid]
    assert await stored_public_id(uid) is None

    report = await service.import_from_file(path)
    assert [row.uid for row in report.written] == [uid]
    assert [row.uid for row in report.not_found] == ["local-gone"]
    assert not report.has_refusals
    assert await stored_public_id(uid) == _uuid(1)

    report = await service.import_from_file(path)
    assert (report.written, [row.uid for row in report.unchanged]) == ([], [uid])
    assert await stored_public_id(uid) == _uuid(1)


async def test_import_refusals(write_file):
    """External nodes are never changed, others with a value only with `replace`"""
    service = PublicIdentifierService()
    [empty] = await _create_without_value("a")
    other = await create_person("b", "B")
    other_value = await stored_public_id(other)
    external = await create_person("c", "C", external=True)
    path = write_file(f"Person,{empty},{_uuid(1)}", f"Person,{other},{_uuid(2)}",
                      f"Person,{external},{_uuid(3)}")

    report = await service.import_from_file(path)
    assert report.has_refusals
    assert [row.uid for row in report.conflicts] == [other]
    assert [row.uid for row in report.external] == [external]
    assert await stored_public_id(empty) == _uuid(1)
    assert await stored_public_id(other) == other_value
    assert await stored_public_id(external) is None

    report = await service.import_from_file(path, replace=True)
    assert report.has_refusals and not report.conflicts
    assert await stored_public_id(other) == _uuid(2)
    assert await stored_public_id(external) is None


async def test_import_exchanged_values(write_file):
    """Two values can be exchanged"""
    uids = [await create_person("a", "A"), await create_person("b", "B")]
    values = [await stored_public_id(uid) for uid in uids]
    await PublicIdentifierService().import_from_file(write_file(
        f"Person,{uids[0]},{values[1]}", f"Person,{uids[1]},{values[0]}"), replace=True)
    assert [await stored_public_id(uid) for uid in uids] == values[::-1]


async def test_import_of_a_value_held_by_another_node(write_file):
    """The whole import is rolled back"""
    uids = [await create_person("a", "A"), await create_person("b", "B")]
    unit_uid = await create_organization("Team", "Équipe", local="T1")
    holder = await create_person("holder", "Holder")
    everyone = [*uids, unit_uid, holder]
    values = [await stored_public_id(uid) for uid in everyone]
    path = write_file(f"Person,{uids[0]},{_uuid(1)}", f"Person,{uids[1]},{values[-1]}",
                      f"OrganizationUnit,{unit_uid},{_uuid(2)}")
    with pytest.raises(ValueError, match="Nothing was imported"):
        await PublicIdentifierService().import_from_file(path, replace=True)
    assert [await stored_public_id(uid) for uid in everyone] == values


async def test_rebuilt_graph(tmp_path):
    """Exported values are restored after the graph is emptied and filled again"""
    service = PublicIdentifierService()

    async def _fill() -> dict[str, str]:
        uids = [await create_person("a", "A"), await create_person("b", "B"),
                await create_organization("Team", "Équipe", local="T1"),
                await create_organization("ResearchUnit", "Unité", local="U1")]
        return {uid: await stored_public_id(uid) for uid in uids}

    original = await _fill()
    await service.export_to_file(tmp_path / "ids.csv")
    await run_query("MATCH (n) DETACH DELETE n")
    rebuilt = await _fill()
    assert not set(original.values()) & set(rebuilt.values())
    report = await service.import_from_file(tmp_path / "ids.csv", replace=True)
    assert len(report.written) == 4 and not report.has_refusals
    assert {uid: await stored_public_id(uid) for uid in original} == original
