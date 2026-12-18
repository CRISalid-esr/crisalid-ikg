// Contributions path (external persons): link identifiers to a person. The caller has already
// discarded identifiers active on another person. A newly created relationship resets the node
// flags from the incoming identifier.
MATCH (p:Person {uid: $person_uid})
UNWIND $identifiers AS identifier
MERGE (i:AgentIdentifier {type: identifier.type, value: identifier.value})
MERGE (p)-[r:HAS_IDENTIFIER]->(i)
  ON CREATE SET
    r.canceled = false,
    i.validated = coalesce(identifier.validated, false) OR coalesce(identifier.authenticated, false),
    i.authenticated = coalesce(identifier.authenticated, false),
    i.authentication_date = CASE
      WHEN coalesce(identifier.authenticated, false) THEN identifier.authentication_date
      ELSE NULL
    END
