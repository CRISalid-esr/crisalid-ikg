// relations of an authority organization other than those it owns (its names, identifiers,
// addresses and places), in both directions
MATCH (o:AuthorityOrganization {uid: $uid})-[r]-()
WHERE NOT (startNode(r) = o AND type(r) IN $owned_relation_types)
RETURN type(r) AS type, count(r) AS count
ORDER BY type;
