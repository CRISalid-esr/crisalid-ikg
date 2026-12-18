// Detach, from external persons, the active HAS_IDENTIFIER edge to the AgentIdentifier with the
// given (type, value) when an internal person actively owns it. The AgentIdentifier node and the
// external Person are left intact.
MATCH (ext:Person {external: true})-[r:HAS_IDENTIFIER]->(ai:AgentIdentifier {type: $identifier_type, value: $identifier_value})
WHERE coalesce(r.canceled, false) = false
  AND EXISTS {
    MATCH (:Person {external: false})-[ri:HAS_IDENTIFIER]->(ai)
    WHERE coalesce(ri.canceled, false) = false
  }
DELETE r
RETURN count(r) AS detached
