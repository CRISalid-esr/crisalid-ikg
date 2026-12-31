MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n)
  AND NOT coalesce(n.external, false)
  AND n.public_id IS NOT NULL
RETURN $label AS label, n.uid AS uid, n.public_id AS public_id
