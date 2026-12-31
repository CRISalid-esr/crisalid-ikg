CREATE (p:Person {uid: $person_uid, display_name: $display_name, external: $external})
SET p.display_name_variants = $display_name_variants
SET p.public_id = CASE
  WHEN coalesce(p.external, false) THEN p.public_id
  ELSE coalesce(p.public_id, randomUUID())
END
WITH p

FOREACH (name IN $names |
  CREATE (pn:PersonName)
  CREATE (p)-[:HAS_NAME]->(pn)

  FOREACH (first_name IN name.first_names |
    MERGE (fn:Literal {
      value:    trim(first_name.value),
      language: coalesce(nullif(trim(first_name.language), ''), 'und'),
      type:     'person_first_name'
    })
    MERGE (pn)-[:HAS_FIRST_NAME]->(fn)
  )

  FOREACH (last_name IN name.last_names |
    MERGE (ln:Literal {
      value:    trim(last_name.value),
      language: coalesce(nullif(trim(last_name.language), ''), 'und'),
      type:     'person_last_name'
    })
    MERGE (pn)-[:HAS_LAST_NAME]->(ln)
  )
)

FOREACH (identifier IN $identifiers |
  CREATE (i:AgentIdentifier {type: identifier.type, value: identifier.value})
  SET i.validated = CASE
    WHEN identifier.validated = true OR identifier.authenticated = true THEN true
    ELSE false
    END,
  i.authenticated = CASE WHEN identifier.authenticated = true THEN true
    ELSE false
    END,
  i.authentication_date = CASE WHEN identifier.authenticated = true
    AND identifier.authentication_date IS NOT NULL THEN identifier.authentication_date
    ELSE NULL
    END
  CREATE (p)-[:HAS_IDENTIFIER]->(i)
)

RETURN p.public_id AS public_id
