MATCH (p:Person)-[:HAS_IDENTIFIER]->(:AgentIdentifier {type: $identifier_type, value: $identifier_value})
RETURN DISTINCT p.uid AS uid
ORDER BY uid
