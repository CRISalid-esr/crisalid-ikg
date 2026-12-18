// Upgrade the flags of an active identifier of a person (never downgrades them).
MATCH (p:Person {uid: $person_uid})-[r:HAS_IDENTIFIER]->(i:AgentIdentifier {type: $identifier.type, value: $identifier.value})
WHERE coalesce(r.canceled, false) = false
SET i.validated = coalesce(i.validated, false)
      OR coalesce($identifier.validated, false)
      OR coalesce($identifier.authenticated, false),
    i.authenticated = coalesce(i.authenticated, false) OR coalesce($identifier.authenticated, false),
    i.authentication_date = CASE
      WHEN coalesce($identifier.authenticated, false)
        AND $identifier.authentication_date IS NOT NULL
      THEN $identifier.authentication_date
      ELSE i.authentication_date
    END
RETURN i.validated AS validated,
       i.authenticated AS authenticated,
       i.authentication_date AS authentication_date
