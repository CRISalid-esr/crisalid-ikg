UNWIND $identifiers AS identifier
MATCH (p:Person)-[r:HAS_IDENTIFIER]->(id:AgentIdentifier)
WHERE id.type = identifier.type AND id.value = identifier.value
  AND coalesce(r.canceled, false) = false
RETURN DISTINCT p.uid AS uid
LIMIT 1
