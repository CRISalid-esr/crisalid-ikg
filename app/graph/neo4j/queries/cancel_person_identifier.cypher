// Cancel (soft-delete) an active, non authenticated identifier of a person: the relationship
// is kept with canceled = true to remember the deletion, and the node loses its validated flag.
MATCH (p:Person {uid: $person_uid})-[r:HAS_IDENTIFIER]->(i:AgentIdentifier {type: $identifier_type, value: $identifier_value})
WHERE coalesce(r.canceled, false) = false
  AND coalesce(i.authenticated, false) = false
SET r.canceled = true,
    i.validated = false
RETURN i.type AS type, i.value AS value
