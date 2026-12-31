import pytest
import pytest_asyncio

from app.amqp.message_mode import MessageMode
from app.models.people import Person
from app.signals import person_created, person_deleted, person_unchanged, person_updated, \
    publications_to_be_updated
from tests.fixtures.responsibility_fixtures import create_organization, run_query

PERSON_UID = "local-jdoe"
ORCID = {"type": "orcid", "value": "0000-0001-2345-6789"}
IDREF = {"type": "idref", "value": "02686018X"}
HARVEST = ("harvest", PERSON_UID, MessageMode.BATCH)


def name(first: str | None, last: str | None) -> dict:
    """A person name, with only the given parts"""
    return {
        "first_names": [{"value": first, "language": "fr"}] if first else [],
        "last_names": [{"value": last, "language": "fr"}] if last else [],
    }


def employment(institution: str, code: str | None = None, **values) -> dict:
    """An employment, with or without position"""
    return {"entity_uid": f"local-{institution}",
            "position": {"code": code} if code else None} | values


def person_data(**values) -> dict:
    """The data of a person with two names, two memberships and two employments"""
    return {
        "display_name": "Jane Doe",
        "display_name_variants": ["J. Doe", "Doe, Jane"],
        "names": [name("Jane", "Doe"), name("Jeanne", "Dupont")],
        "identifiers": [{"type": "local", "value": "jdoe"}, dict(ORCID)],
        "memberships": [{"entity_uid": "local-U1"}, {"entity_uid": "local-U2"}],
        "employments": [employment("UNIV1", "MCF"), employment("UNIV2", "PR")],
    } | values


def build_person(**values) -> Person:
    """The same person, as a model"""
    return Person(**person_data(**values))


def name_values(person: Person) -> list[tuple[list[str], list[str]]]:
    """The first and last names of each name of a person, in a stable order"""
    return sorted((sorted(literal.value for literal in item.first_names),
                   sorted(literal.value for literal in item.last_names))
                  for item in person.names)


def membership_uids(person: Person) -> list[str]:
    """The structures of a person, in a stable order"""
    return sorted(membership.entity_uid for membership in person.memberships)


def employment_values(person: Person) -> list[tuple[str, str]]:
    """The institutions and position codes of a person, in a stable order"""
    return sorted((item.entity_uid, item.position.code if item.position else "")
                  for item in person.employments)


async def orphan_names_count() -> int:
    """Number of names without person"""
    rows = await run_query(
        "MATCH (n:PersonName) WHERE NOT (n)<-[:HAS_NAME]-(:Person) RETURN count(n) AS value")
    return rows[0]["value"]


@pytest_asyncio.fixture(name="person_structures")
async def fixture_person_structures(reset_graph) -> None:  # pylint: disable=unused-argument
    """Three research units and two institutions"""
    for local in ("U1", "U2", "U3"):
        await create_organization("ResearchUnit", f"Unité {local}", local=local)
    for local in ("UNIV1", "UNIV2"):
        await create_organization("Institution", f"Université {local}", local=local)


@pytest.fixture(name="sent_signals")
def fixture_sent_signals():
    """The person events and harvest requests sent, in order: name, person uid and mode"""
    sent = []

    def _receiver(signal_name: str):
        async def _receive(_, payload, mode=MessageMode.BATCH):
            uid = payload["person_uid"] if isinstance(payload, dict) else payload
            sent.append((signal_name, uid, mode))

        return _receive

    receivers = {signal: _receiver(signal_name) for signal, signal_name in (
        (person_created, "created"), (person_updated, "updated"),
        (person_unchanged, "unchanged"), (person_deleted, "deleted"),
        (publications_to_be_updated, "harvest"))}
    for signal, receiver in receivers.items():
        signal.connect(receiver)
    yield sent
    for signal, receiver in receivers.items():
        signal.disconnect(receiver)
