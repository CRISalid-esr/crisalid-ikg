// Detach and delete owned nodes by uid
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
DETACH DELETE n
