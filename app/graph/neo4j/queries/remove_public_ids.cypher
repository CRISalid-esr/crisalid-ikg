MATCH (n:Person|OrganizationUnit)
WHERE $label IN labels(n) AND n.uid IN $uids
REMOVE n.public_id
