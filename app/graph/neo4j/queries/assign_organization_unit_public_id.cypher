MATCH (o:OrganizationUnit {uid: $uid})
SET o.public_id = CASE
  WHEN coalesce(o.external, false) THEN o.public_id
  ELSE coalesce(o.public_id, randomUUID())
END
RETURN o.public_id AS public_id
