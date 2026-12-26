UNWIND range(0, size($uids) - 1) AS position
MATCH (p:Person {uid: $uids[position]})
RETURN p.uid AS uid,
       p.display_name AS display_name,
       coalesce(p.external, false) AS external,
       [(p)-[:HAS_IDENTIFIER]->(i:AgentIdentifier) | i {.type, .value}] AS identifiers
ORDER BY position
