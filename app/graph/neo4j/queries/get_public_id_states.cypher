MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n) AND n.uid IN $uids
RETURN n.uid AS uid, coalesce(n.external, false) AS external, n.public_id AS public_id
