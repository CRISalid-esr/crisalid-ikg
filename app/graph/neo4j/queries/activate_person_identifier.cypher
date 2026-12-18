// Make the person's relationship to the node of $identifier active, and set the node flags
// from $identifier. When $previous_value is given (and differs), the person's relationship to
// the node of ($identifier.type, $previous_value) is re-pointed onto the new node: its
// properties are kept, the old relationship is deleted and the old node is left untouched.
// Otherwise the relationship to the new node is created, or re-activated if it exists.
MATCH (p:Person {uid: $person_uid})
MERGE (i:AgentIdentifier {type: $identifier.type, value: $identifier.value})
WITH p, i
OPTIONAL MATCH (p)-[old:HAS_IDENTIFIER]->(:AgentIdentifier {type: $identifier.type, value: $previous_value})
WHERE $previous_value IS NOT NULL AND $previous_value <> $identifier.value
WITH p, i, old, CASE WHEN old IS NULL THEN {} ELSE properties(old) END AS old_properties
MERGE (p)-[r:HAS_IDENTIFIER]->(i)
SET r += old_properties
SET r.canceled = false,
    i.validated = coalesce($identifier.validated, false) OR coalesce($identifier.authenticated, false),
    i.authenticated = coalesce($identifier.authenticated, false),
    i.authentication_date = CASE
      WHEN coalesce($identifier.authenticated, false) THEN $identifier.authentication_date
      ELSE NULL
    END
FOREACH (_ IN CASE WHEN old IS NULL THEN [] ELSE [1] END | DELETE old)
RETURN i.type AS type, i.value AS value
