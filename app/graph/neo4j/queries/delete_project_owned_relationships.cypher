// Remove the relationships written from a project message, around the given owned nodes.
// Shared nodes (agents, literals, identifiers) are kept, only their edges go.
CALL {
  UNWIND $project_uids AS uid
  MATCH (n:Project {uid: uid})
  RETURN n
  UNION
  UNWIND $contribution_uids AS uid
  MATCH (n:ProjectContribution {uid: uid})
  RETURN n
  UNION
  UNWIND $funding_uids AS uid
  MATCH (n:Funding {uid: uid})
  RETURN n
  UNION
  UNWIND $application_uids AS uid
  MATCH (n:FundingApplication {uid: uid})
  RETURN n
}
WITH DISTINCT n
OPTIONAL MATCH (n)-[outgoing:IS_PART_OF|HAS_NAME|HAS_DESCRIPTION|HAS_IDENTIFIER|FUNDED_BY|HAS_TARGET|ASSOCIATED_TO|REQUESTS]->()
DELETE outgoing
WITH DISTINCT n
OPTIONAL MATCH ()-[incoming:HAS_CONTRIBUTION|PROVIDES|IS_REQUESTER_IN|IS_ADDRESSEE_OF]->(n)
DELETE incoming
// A funding belongs to the last message containing it: remove the FUNDED_BY edges
// from any other project or part; the project being written recreates its own
WITH count(*) AS done
UNWIND $funding_uids AS uid
MATCH (:Project)-[funded_by:FUNDED_BY]->(:Funding {uid: uid})
DELETE funded_by
