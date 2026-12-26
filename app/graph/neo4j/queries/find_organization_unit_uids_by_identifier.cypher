MATCH (o:OrganizationUnit)-[:HAS_IDENTIFIER]->(:AgentIdentifier {type: $identifier_type, value: $identifier_value})
WHERE $label IS NULL OR $label IN labels(o)
RETURN DISTINCT o.uid AS uid
ORDER BY uid
