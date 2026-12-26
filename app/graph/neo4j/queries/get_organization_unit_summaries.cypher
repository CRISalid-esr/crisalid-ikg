MATCH (o:OrganizationUnit)
WHERE o.uid IN $uids
RETURN o.uid AS uid,
       labels(o) AS node_labels,
       o.generic_type AS generic_type,
       coalesce(o.external, false) AS external,
       [(o)-[:HAS_LONG_LABEL]->(l:Literal) | l {.value, .language}] AS long_labels,
       [(o)-[:HAS_SHORT_LABEL]->(l:Literal) | l {.value, .language}] AS short_labels,
       [(o)-[:HAS_IDENTIFIER]->(i:AgentIdentifier) | i {.type, .value}] AS identifiers
ORDER BY uid
