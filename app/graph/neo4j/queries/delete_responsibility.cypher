// Both ends are optional: a responsibility that lost one of them can still be deleted
MATCH (r:Responsibility {uid: $uid})
WITH r,
     head([(p:Person)-[:HAS_RESPONSIBILITY]->(r) | p.uid]) AS person_uid,
     head([(r)-[:HAS_TARGET]->(o:OrganizationUnit) | o.uid]) AS organization_uid
DETACH DELETE r
RETURN person_uid, organization_uid
