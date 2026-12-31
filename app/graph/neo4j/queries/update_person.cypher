MERGE (p:Person {uid: $person_uid})
SET p.display_name = $display_name,
p.display_name_variants = $display_name_variants,
p.external = $external
SET p.public_id = CASE
  WHEN coalesce(p.external, false) THEN p.public_id
  ELSE coalesce(p.public_id, randomUUID())
END
RETURN p.public_id AS public_id
