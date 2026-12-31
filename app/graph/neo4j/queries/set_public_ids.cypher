// $public_ids maps each uid to its public identifier
MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n) AND n.uid IN keys($public_ids)
SET n.public_id = $public_ids[n.uid]
