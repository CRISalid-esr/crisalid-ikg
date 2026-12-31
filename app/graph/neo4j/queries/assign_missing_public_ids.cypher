MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n)
  AND NOT coalesce(n.external, false)
  AND n.public_id IS NULL
WITH n LIMIT $batch_size
SET n.public_id = randomUUID()
RETURN count(n) AS count
