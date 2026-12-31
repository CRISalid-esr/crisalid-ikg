MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n)
  AND NOT coalesce(n.external, false)
  AND n.public_id IS NULL
RETURN count(n) AS count
