"""
Helpers for person identifier ownership tests: raw graph setup (to build legacy or
otherwise unreachable states), relationship inspection and graph-wide invariants.
"""
from contextlib import contextmanager

from app.graph.neo4j.neo4j_connexion import Neo4jConnexion
from app.models.people import Person
from app.services.people.people_service import PeopleService


async def run_query(query: str, **params) -> list[dict]:
    """Run a raw Cypher query and return its records as dicts."""
    async with Neo4jConnexion().get_driver() as driver:
        async with driver.session() as session:
            result = await session.run(query, **params)
            return await result.data()


# pylint: disable-next=too-many-arguments
async def force_link_identifier(person_uid: str, identifier_type: str, value: str, *,
                                canceled: bool | None = None, validated: bool = False,
                                authenticated: bool = False,
                                authentication_date: str | None = None) -> None:
    """
    Link a person to an AgentIdentifier node bypassing every business rule
    (to simulate legacy data or states produced by earlier steps).
    """
    await run_query(
        """
        MATCH (p:Person {uid: $person_uid})
        MERGE (i:AgentIdentifier {type: $type, value: $value})
        SET i.validated = $validated, i.authenticated = $authenticated,
            i.authentication_date = CASE WHEN $authentication_date IS NULL THEN NULL
                                         ELSE datetime($authentication_date) END
        CREATE (p)-[r:HAS_IDENTIFIER]->(i)
        FOREACH (_ IN CASE WHEN $canceled IS NULL THEN [] ELSE [1] END |
          SET r.canceled = $canceled)
        """,
        person_uid=person_uid, type=identifier_type, value=value, canceled=canceled,
        validated=validated, authenticated=authenticated,
        authentication_date=authentication_date)


async def create_orphan_identifier(identifier_type: str, value: str, *,
                                   validated: bool = False,
                                   authenticated: bool = False) -> None:
    """Create an AgentIdentifier node linked to nobody (left over by the former behaviour)."""
    await run_query(
        """
        MERGE (i:AgentIdentifier {type: $type, value: $value})
        SET i.validated = $validated, i.authenticated = $authenticated,
            i.authentication_date = CASE WHEN $authenticated THEN datetime() ELSE NULL END
        """,
        type=identifier_type, value=value, validated=validated, authenticated=authenticated)


async def person_links(person_uid: str) -> list[dict]:
    """Every HAS_IDENTIFIER relationship of a person (active and canceled) with node flags."""
    return await run_query(
        """
        MATCH (:Person {uid: $person_uid})-[r:HAS_IDENTIFIER]->(i:AgentIdentifier)
        RETURN i.type AS type, i.value AS value,
               coalesce(r.canceled, false) AS canceled,
               coalesce(i.validated, false) AS validated,
               coalesce(i.authenticated, false) AS authenticated,
               i.authentication_date AS authentication_date
        ORDER BY type, value
        """, person_uid=person_uid)


async def person_links_of_type(person_uid: str, identifier_type: str) -> list[dict]:
    """HAS_IDENTIFIER relationships of a person for one identifier type."""
    return [link for link in await person_links(person_uid) if link["type"] == identifier_type]


async def node_holders(identifier_type: str, value: str) -> list[dict]:
    """Persons linked to an AgentIdentifier node, with the canceled state of each link."""
    return await run_query(
        """
        MATCH (p:Person)-[r:HAS_IDENTIFIER]->(:AgentIdentifier {type: $type, value: $value})
        RETURN p.uid AS uid, coalesce(r.canceled, false) AS canceled
        ORDER BY uid
        """, type=identifier_type, value=value)


async def node_flags(identifier_type: str, value: str) -> dict | None:
    """Flags of an AgentIdentifier node, or None if the node does not exist."""
    rows = await run_query(
        """
        MATCH (i:AgentIdentifier {type: $type, value: $value})
        RETURN coalesce(i.validated, false) AS validated,
               coalesce(i.authenticated, false) AS authenticated,
               i.authentication_date AS authentication_date
        """, type=identifier_type, value=value)
    return rows[0] if rows else None


async def assert_identifier_invariants() -> None:
    """
    Graph-wide invariants of the identifier ownership model:
    - an AgentIdentifier node has at most one active relationship;
    - a person has at most one active relationship per identifier type;
    - a person has at most one relationship per identifier type (canceled ones are re-used).
    """
    shared_nodes = await run_query(
        """
        MATCH (p:Person)-[r:HAS_IDENTIFIER]->(i:AgentIdentifier)
        WHERE coalesce(r.canceled, false) = false
        WITH i, collect(p.uid) AS holders
        WHERE size(holders) > 1
        RETURN i.type AS type, i.value AS value, holders
        """)
    assert shared_nodes == [], f"identifier active on several persons: {shared_nodes}"
    duplicated_types = await run_query(
        """
        MATCH (p:Person)-[r:HAS_IDENTIFIER]->(i:AgentIdentifier)
        WITH p, i.type AS type, collect(i.value) AS values
        WHERE size(values) > 1
        RETURN p.uid AS uid, type, values
        """)
    assert duplicated_types == [], \
        f"several relationships of the same type on a person: {duplicated_types}"


async def create_internal_person(uid_value: str, identifiers: list[dict],
                                 display_name: str = "Test Person") -> Person:
    """Create an internal person (no membership / employment) through the directory path."""
    person = Person(uid=f"local-{uid_value}", display_name=display_name, external=False,
                    identifiers=[{"type": "local", "value": uid_value}, *identifiers])
    await PeopleService().create_person(person)
    return person


async def create_external_person(uid: str, identifiers: list[dict],
                                 display_name: str = "External Person") -> Person:
    """Create an external person and link identifiers bypassing the rules."""
    person = Person(uid=uid, display_name=display_name, external=True, identifiers=[])
    await PeopleService().create_person(person)
    for identifier in identifiers:
        await force_link_identifier(uid, identifier["type"], identifier["value"])
    return person


def directory_update(person: Person, identifiers: list[dict]) -> Person:
    """A directory (cdb) message for an existing person: no flags on identifiers."""
    return Person(uid=person.uid, display_name=person.display_name, external=False,
                  identifiers=[{"type": "local", "value": person.uid.removeprefix("local-")},
                               *identifiers])


@contextmanager
def recorded_signals(*signals):
    """Record the payloads / kwargs sent on the given blinker signals."""
    records: dict = {signal.name: [] for signal in signals}
    receivers = []
    for signal in signals:
        async def receiver(_sender=None, _name=signal.name, **kwargs):
            records[_name].append(kwargs)

        receivers.append(receiver)
        signal.connect(receiver)
    try:
        yield records
    finally:
        for signal, receiver in zip(signals, receivers):
            signal.disconnect(receiver)
