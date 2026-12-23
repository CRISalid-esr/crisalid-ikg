// Edges from resolved agents (persons, organization units, authority organizations)
// to project contributions, fundings and funding applications
UNWIND $edges AS edge
CALL {
  WITH edge
  MATCH (a:Person {uid: edge.agent_uid})
  WHERE edge.agent_label = 'Person'
  RETURN a
  UNION
  WITH edge
  MATCH (a:OrganizationUnit {uid: edge.agent_uid})
  WHERE edge.agent_label = 'OrganizationUnit'
  RETURN a
  UNION
  WITH edge
  MATCH (a:AuthorityOrganization {uid: edge.agent_uid})
  WHERE edge.agent_label = 'AuthorityOrganization'
  RETURN a
}
CALL {
  WITH edge
  MATCH (t:ProjectContribution {uid: edge.target_uid})
  WHERE edge.relationship = 'HAS_CONTRIBUTION'
  RETURN t
  UNION
  WITH edge
  MATCH (t:Funding {uid: edge.target_uid})
  WHERE edge.relationship = 'PROVIDES'
  RETURN t
  UNION
  WITH edge
  MATCH (t:FundingApplication {uid: edge.target_uid})
  WHERE edge.relationship IN ['IS_REQUESTER_IN', 'IS_ADDRESSEE_OF']
  RETURN t
}
FOREACH (_ IN CASE WHEN edge.relationship = 'HAS_CONTRIBUTION' THEN [1] ELSE [] END |
  MERGE (a)-[:HAS_CONTRIBUTION]->(t))
FOREACH (_ IN CASE WHEN edge.relationship = 'PROVIDES' THEN [1] ELSE [] END |
  MERGE (a)-[:PROVIDES {position: edge.position}]->(t))
FOREACH (_ IN CASE WHEN edge.relationship = 'IS_REQUESTER_IN' THEN [1] ELSE [] END |
  MERGE (a)-[:IS_REQUESTER_IN {position: edge.position}]->(t))
FOREACH (_ IN CASE WHEN edge.relationship = 'IS_ADDRESSEE_OF' THEN [1] ELSE [] END |
  MERGE (a)-[:IS_ADDRESSEE_OF {position: edge.position}]->(t))
