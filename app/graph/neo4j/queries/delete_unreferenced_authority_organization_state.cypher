// delete a state, with the relations it owns, only if it has no other relation
MATCH (o:AuthorityOrganizationState {uid: $uid})
WHERE NOT EXISTS {
  MATCH (o)-[r]-()
  WHERE NOT (startNode(r) = o AND type(r) IN $owned_relation_types)
}
DETACH DELETE o
RETURN count(*) AS deleted;
