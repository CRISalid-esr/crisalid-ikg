// Every HAS_IDENTIFIER relationship of a person, active and canceled, with the node flags.
MATCH (p:Person {uid: $person_uid})-[r:HAS_IDENTIFIER]->(i:AgentIdentifier)
RETURN i.type AS type,
       i.value AS value,
       coalesce(r.canceled, false) AS canceled,
       coalesce(i.validated, false) AS validated,
       coalesce(i.authenticated, false) AS authenticated,
       i.authentication_date AS authentication_date
ORDER BY canceled, type, value
