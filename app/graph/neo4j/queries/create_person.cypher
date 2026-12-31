CREATE (p:Person {uid: $person_uid, display_name: $display_name, external: $external})
SET p.display_name_variants = $display_name_variants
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
// Identifiers are linked afterwards by PersonDAO (identifier ownership rules).
