import re

import pytest_asyncio

from tests.fixtures.responsibility_fixtures import run_query, run_setup

UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
FORGED = "11111111-1111-4111-8111-111111111111"


def is_uuid4(value: str | None) -> bool:
    """Whether a value is a lowercase UUID version 4"""
    return bool(value and UUID4.fullmatch(value))


async def stored_public_id(uid: str) -> str | None:
    """The public identifier stored on an existing node"""
    rows = await run_query(
        "MATCH (n:Person|OrganizationUnit {uid: $uid}) RETURN n.public_id AS value", uid=uid)
    assert len(rows) == 1
    return rows[0]["value"]


async def set_public_id(uid: str, value: str | None) -> None:
    """Set or, with None, remove the public identifier of a node"""
    await run_query(
        "MATCH (n:Person|OrganizationUnit {uid: $uid}) SET n.public_id = $value",
        uid=uid, value=value)


@pytest_asyncio.fixture(name="constraints")
async def fixture_constraints(reset_graph):  # pylint: disable=unused-argument
    """The constraints of the application, in the graph emptied before each test"""
    await run_setup()
